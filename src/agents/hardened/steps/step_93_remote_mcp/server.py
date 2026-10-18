"""Entra-protected HTTP MCP server, hosted locally or as an Azure Functions custom handler."""

from __future__ import annotations

import functools
import os
import json
import time
from typing import Any

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from agents.hardened.steps.step_93_remote_mcp.audit import (
    write_authorization_event,
)
from agents.hardened.steps.step_93_remote_mcp.auth import (
    CREDIT_COMMITTEE_ROLE,
    AuthorizationError,
    EntraPrincipal,
    EntraTokenVerifier,
    require_role,
)
import bank.database as _database

# Open the database on the first tool call, not at import: a cold start or a
# paused serverless database must not crash the worker. This has to run before
# bank.mcp_server is imported, because that module connects at import time.
_open_database = _database.init_db
_database.init_db = lambda: _database.LazyConnection(_open_database)

from bank.mcp_server import handle_call_tool  # noqa: E402
from bank.mcp_server import conn as bank_connection  # noqa: E402
from bank.database import get_loan as get_loan_record  # noqa: E402
from common import load_env  # noqa: E402
from common.trace import brief, get_trace, reset_request_id, set_request_id  # noqa: E402

trace = get_trace("mcp")


def _caller() -> str:
    token = get_access_token()
    if token is None:
        return "anonymous"
    claims = token.claims or {}
    who = claims.get("upn") or claims.get("preferred_username") or "?"
    return f"{who} oid={str(token.subject)[:8]} roles={claims.get('roles', [])}"


def _request_id_header(server: FastMCP) -> str | None:
    """The X-Request-Id sent by the agent, if this call came over HTTP."""
    try:
        request = server.get_context().request_context.request
        return request.headers.get("x-request-id") if request else None
    except Exception:
        return None


def _traced(server: FastMCP):
    """Trace one tool call: who called, with what, outcome and duration."""

    def decorate(tool):
        @functools.wraps(tool)
        async def wrapper(*args, **kwargs):
            request_id = _request_id_header(server)
            token = set_request_id(request_id) if request_id else None
            started = time.perf_counter()
            arguments = brief(
                ", ".join(f"{key}={value!r}" for key, value in kwargs.items()), 120
            )
            trace.info("tool %s(%s) caller=%s", tool.__name__, arguments, _caller())
            try:
                result = await tool(*args, **kwargs)
            except AuthorizationError:
                trace.warning(
                    "tool %s DENIED ms=%d",
                    tool.__name__,
                    (time.perf_counter() - started) * 1000,
                )
                raise
            except Exception as error:
                trace.error(
                    "tool %s ERROR %s: %s ms=%d",
                    tool.__name__,
                    type(error).__name__,
                    brief(error, 160),
                    (time.perf_counter() - started) * 1000,
                )
                raise
            else:
                failed = str(result).startswith('{"error"')
                trace.info(
                    "tool %s %s ms=%d result=%s",
                    tool.__name__,
                    "returned-error" if failed else "ok",
                    (time.perf_counter() - started) * 1000,
                    brief(result, 70),
                )
                return result
            finally:
                if token is not None:
                    reset_request_id(token)

        return wrapper

    return decorate


def _required_setting(name: str, alias: str | None = None) -> str:
    load_env()
    value = os.getenv(name) or (os.getenv(alias) if alias else None)
    if not value:
        raise RuntimeError(f"Required environment variable is not set: {name}")
    return value


def _transport_security() -> TransportSecuritySettings | None:
    """Accept the Function App's public host name as well as localhost.

    The MCP SDK validates the Host header (DNS-rebinding protection) and by
    default admits only localhost, which would reject every request that arrives
    through the Functions host under its *.azurewebsites.net name. The protection
    stays on; the public name is added to the allow-list. Extra names (for
    example a custom domain) go in MCP_ALLOWED_HOSTS, comma separated.
    """
    hosts = [h.strip() for h in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    site = os.getenv("WEBSITE_HOSTNAME", "").strip()
    if site:
        hosts.append(site)
    if not hosts:
        return None  # SDK default: localhost only
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", *hosts],
        allowed_origins=[
            "http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*",
            *[f"https://{host}" for host in hosts],
        ],
    )


def _listen_port() -> int:
    # The Functions host tells a custom handler which port to listen on.
    return int(os.getenv("FUNCTIONS_CUSTOMHANDLER_PORT") or os.getenv("MCP_PORT", "8000"))


def create_server() -> FastMCP:
    tenant_id = _required_setting("ENTRA_TENANT_ID")
    api_client_id = _required_setting(
        "ENTRA_MCP_API_CLIENT_ID", "MCP_API_CLIENT_ID"
    )
    resource_server_url = os.getenv(
        "MCP_SERVER_URL", "http://localhost:8000/mcp"
    )
    issuer_url = f"https://login.microsoftonline.com/{tenant_id}/v2.0"
    required_scope = "access_as_user"

    server = FastMCP(
        "MidtownBank Hardened MCP",
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=_listen_port(),
        stateless_http=True,
        transport_security=_transport_security(),
        token_verifier=EntraTokenVerifier(tenant_id, api_client_id),
        auth=AuthSettings(
            issuer_url=issuer_url,
            resource_server_url=resource_server_url,
            required_scopes=[required_scope],
        ),
    )

    async def call_baseline(name: str, arguments: dict[str, Any]) -> str:
        result = await handle_call_tool(name, arguments)
        return result[0].text

    @server.tool()
    @_traced(server)
    async def get_customer(customer_id: int) -> str:
        """Get a bank customer by ID."""
        return await call_baseline("get_customer", {"customer_id": customer_id})

    @server.tool()
    @_traced(server)
    async def list_customers() -> str:
        """List all bank customers."""
        return await call_baseline("list_customers", {})

    @server.tool()
    @_traced(server)
    async def get_account(account_id: int) -> str:
        """Get a bank account by ID."""
        return await call_baseline("get_account", {"account_id": account_id})

    @server.tool()
    @_traced(server)
    async def list_customer_accounts(customer_id: int) -> str:
        """List all accounts belonging to a customer."""
        return await call_baseline(
            "get_customer_accounts", {"customer_id": str(customer_id)}
        )

    @server.tool()
    @_traced(server)
    async def get_loan(loan_id: str) -> str:
        """Get a loan by ID."""
        loan = get_loan_record(bank_connection, loan_id)
        if not loan:
            return json.dumps({"error": "Loan application not found"})
        return json.dumps(loan.model_dump(), default=str)

    @server.tool()
    @_traced(server)
    async def get_pending_loans() -> str:
        """List loan applications awaiting a decision."""
        return await call_baseline("get_pending_loans", {})

    @server.tool()
    @_traced(server)
    async def list_transactions(account_id: int, limit: int = 20) -> str:
        """List recent transactions for an account."""
        return await call_baseline(
            "list_transactions", {"account_id": account_id, "limit": limit}
        )

    @server.tool()
    @_traced(server)
    async def write_off_loan(loan_id: str, reason: str) -> str:
        """Write off an outstanding loan when the caller is authorized."""
        access_token = get_access_token()
        if access_token is None:
            raise PermissionError("AUTHENTICATION_REQUIRED")

        principal = EntraPrincipal.from_access_token(access_token)
        correlation_id = str((access_token.claims or {}).get("jti", ""))
        try:
            require_role(principal, CREDIT_COMMITTEE_ROLE)
        except AuthorizationError:
            write_authorization_event(
                principal,
                tool="write_off_loan",
                resource=f"loan:{loan_id}",
                decision="denied",
                correlation_id=correlation_id,
            )
            raise AuthorizationError(
                "403 FORBIDDEN: INSUFFICIENT_PRIVILEGES"
            ) from None

        write_authorization_event(
            principal,
            tool="write_off_loan",
            resource=f"loan:{loan_id}",
            decision="allowed",
            correlation_id=correlation_id,
        )
        return await call_baseline(
            "write_off_loan", {"application_id": loan_id, "reason": reason}
        )

    return server


def main() -> None:
    # With a lazy connection nothing has touched the database yet, so log the
    # backend now to keep the startup line at process start.
    _database.log_backend_startup()
    create_server().run(transport="streamable-http")


if __name__ == "__main__":
    main()