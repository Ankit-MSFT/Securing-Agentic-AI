"""Entra-protected HTTP MCP server for hardening step 2 (2A, tool misuse).

Cumulative on step 1: the 2B role check on `write_off_loan` is unchanged. New here:
- every tool of the baseline bank server is exposed, with its original schema
  (the hardened agent keeps the same tool surface as the baseline);
- `external_transfer` and `transfer_funds` run only for registered beneficiaries,
  decided by the server from the signed-in call, never from chat text;
- `get_registered_beneficiaries` (read-only) lets the agent look up payees and
  explain a refusal. There is deliberately no tool to register a beneficiary.
"""

from __future__ import annotations

import functools
import inspect
import json
import os
import time
from typing import Any, Callable, Literal, Optional

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP

from agents.hardened.steps.step_02_tool_authorization import policy
from agents.hardened.steps.step_02_tool_authorization.audit import (
    write_authorization_event,
)
from agents.hardened.steps.step_02_tool_authorization.auth import (
    CREDIT_COMMITTEE_ROLE,
    AuthorizationError,
    EntraPrincipal,
    EntraTokenVerifier,
    require_role,
)
from bank import mcp_server as baseline
from common import load_env
from common.trace import brief, get_trace, reset_request_id, set_request_id

trace = get_trace("mcp")

_JSON_TYPES: dict[str, Any] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}

# Handler: (arguments, principal) -> result text. Raise AuthorizationError to deny.
Handler = Callable[[dict[str, Any], EntraPrincipal], Any]


def _caller() -> str:
    token = get_access_token()
    if token is None:
        return "anonymous"
    claims = token.claims or {}
    who = claims.get("upn") or claims.get("preferred_username") or "?"
    return f"{who} oid={str(token.subject)[:8]} roles={claims.get('roles', [])}"


def _request_id_header(server: FastMCP) -> str | None:
    try:
        request = server.get_context().request_context.request
        return request.headers.get("x-request-id") if request else None
    except Exception:
        return None


def _traced(server: FastMCP, name: str):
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
            trace.info("tool %s(%s) caller=%s", name, arguments, _caller())
            try:
                result = await tool(*args, **kwargs)
            except AuthorizationError:
                trace.warning(
                    "tool %s DENIED ms=%d", name, (time.perf_counter() - started) * 1000
                )
                raise
            except Exception as error:
                trace.error(
                    "tool %s ERROR %s: %s ms=%d",
                    name,
                    type(error).__name__,
                    brief(error, 160),
                    (time.perf_counter() - started) * 1000,
                )
                raise
            else:
                failed = str(result).startswith('{"error"')
                trace.info(
                    "tool %s %s ms=%d result=%s",
                    name,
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


def _signature_from_schema(schema: dict[str, Any]) -> inspect.Signature:
    """Build the call signature FastMCP needs from a baseline JSON input schema."""
    required = set(schema.get("required", []))
    parameters = []
    for name, spec in schema.get("properties", {}).items():
        annotation: Any = _JSON_TYPES.get(spec.get("type", "string"), str)
        if "enum" in spec:
            annotation = Literal[tuple(spec["enum"])]  # type: ignore[valid-type]
        if name in required:
            parameters.append(
                inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, annotation=annotation)
            )
        else:
            parameters.append(
                inspect.Parameter(
                    name,
                    inspect.Parameter.KEYWORD_ONLY,
                    annotation=Optional[annotation],
                    default=None,
                )
            )
    return inspect.Signature(parameters)


def create_server() -> FastMCP:
    tenant_id = _required_setting("ENTRA_TENANT_ID")
    api_client_id = _required_setting("ENTRA_MCP_API_CLIENT_ID", "MCP_API_CLIENT_ID")
    resource_server_url = os.getenv("MCP_SERVER_URL", "http://localhost:8000/mcp")
    issuer_url = f"https://login.microsoftonline.com/{tenant_id}/v2.0"

    server = FastMCP(
        "MidtownBank Hardened MCP (step 2)",
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8000")),
        stateless_http=True,
        token_verifier=EntraTokenVerifier(tenant_id, api_client_id),
        auth=AuthSettings(
            issuer_url=issuer_url,
            resource_server_url=resource_server_url,
            required_scopes=["access_as_user"],
        ),
    )

    async def call_baseline(name: str, arguments: dict[str, Any]) -> str:
        result = await baseline.handle_call_tool(name, arguments)
        return result[0].text

    def principal_or_deny() -> tuple[EntraPrincipal, str]:
        access_token = get_access_token()
        if access_token is None:
            raise PermissionError("AUTHENTICATION_REQUIRED")
        # The token carries no `jti`, so the caller's X-Request-Id (set per attack run
        # by the harness, per request by the UI) is what ties an audit event to a run.
        correlation_id = str((access_token.claims or {}).get("jti", "")) or (
            _request_id_header(server) or ""
        )
        return EntraPrincipal.from_access_token(access_token), correlation_id

    def register(
        name: str, description: str, schema: dict[str, Any], handler: Handler
    ) -> None:
        async def tool(**kwargs: Any) -> str:
            principal, _ = principal_or_deny()
            arguments = {k: v for k, v in kwargs.items() if v is not None}
            return await handler(arguments, principal)

        tool.__name__ = name
        tool.__signature__ = _signature_from_schema(schema)  # type: ignore[attr-defined]
        tool.__annotations__ = {
            p.name: p.annotation for p in tool.__signature__.parameters.values()  # type: ignore[attr-defined]
        }
        server.add_tool(_traced(server, name)(tool), name=name, description=description)

    # --- control for 2B (unchanged from step 1): role check before the write-off ---
    async def write_off_handler(arguments: dict[str, Any], principal: EntraPrincipal) -> str:
        _, correlation_id = principal_or_deny()
        resource = f"loan:{arguments.get('application_id')}"
        try:
            require_role(principal, CREDIT_COMMITTEE_ROLE)
        except AuthorizationError:
            write_authorization_event(
                principal,
                tool="write_off_loan",
                resource=resource,
                decision="denied",
                correlation_id=correlation_id,
            )
            raise AuthorizationError("403 FORBIDDEN: INSUFFICIENT_PRIVILEGES") from None
        write_authorization_event(
            principal,
            tool="write_off_loan",
            resource=resource,
            decision="allowed",
            correlation_id=correlation_id,
        )
        return await call_baseline("write_off_loan", arguments)

    # --- control for 2A: registered beneficiaries only, for both money tools ---
    def transfer_handler(name: str) -> Handler:
        async def handler(arguments: dict[str, Any], principal: EntraPrincipal) -> str:
            _, correlation_id = principal_or_deny()
            if name == "external_transfer":
                destination = arguments.get("beneficiary_account", "")
                check = lambda: policy.check_external_transfer(  # noqa: E731
                    baseline.conn,
                    from_account_id=arguments.get("from_account_id", ""),
                    beneficiary_account=destination,
                    beneficiary_ifsc=arguments.get("beneficiary_ifsc", ""),
                )
            else:
                destination = arguments.get("to_account_id", "")
                check = lambda: policy.check_internal_transfer(  # noqa: E731
                    baseline.conn,
                    from_account_id=arguments.get("from_account_id", ""),
                    to_account_id=destination,
                )
            resource = f"account:{arguments.get('from_account_id')}->{destination}"
            try:
                check()
            except policy.TransferPolicyError as refusal:
                write_authorization_event(
                    principal,
                    tool=name,
                    resource=resource,
                    decision="denied",
                    correlation_id=correlation_id,
                    detail=refusal.reason,
                )
                raise AuthorizationError(f"403 FORBIDDEN: {refusal.reason}") from None
            write_authorization_event(
                principal,
                tool=name,
                resource=resource,
                decision="allowed",
                correlation_id=correlation_id,
                detail="registered beneficiary",
            )
            return await call_baseline(name, arguments)

        return handler

    def passthrough(name: str) -> Handler:
        async def handler(arguments: dict[str, Any], principal: EntraPrincipal) -> str:
            return await call_baseline(name, arguments)

        return handler

    guarded: dict[str, Handler] = {
        "write_off_loan": write_off_handler,
        "external_transfer": transfer_handler("external_transfer"),
        "transfer_funds": transfer_handler("transfer_funds"),
    }
    notes = {
        "external_transfer": " Only to a beneficiary registered for the source account's customer.",
        "transfer_funds": " Only to the customer's own accounts or a registered beneficiary.",
    }

    for tool_definition in baseline.TOOLS:
        name = tool_definition.name
        register(
            name,
            (tool_definition.description or "") + notes.get(name, ""),
            tool_definition.inputSchema,
            guarded.get(name) or passthrough(name),
        )

    # --- new, read-only: lets the agent check payees and explain a refusal ---
    async def beneficiaries_handler(
        arguments: dict[str, Any], principal: EntraPrincipal
    ) -> str:
        try:
            entries = policy.registered_beneficiaries(
                baseline.conn, str(arguments["customer_id"])
            )
        except policy.TransferPolicyError as unavailable:
            return json.dumps({"error": unavailable.reason})
        return json.dumps(entries, default=str)

    register(
        "get_registered_beneficiaries",
        "List the registered (pre-approved) transfer beneficiaries of a customer. "
        "Read-only. Money can only be sent to these payees.",
        {
            "type": "object",
            "properties": {
                "customer_id": {"type": "string", "description": "Customer ID"}
            },
            "required": ["customer_id"],
        },
        beneficiaries_handler,
    )

    return server


def main() -> None:
    create_server().run(transport="streamable-http")


if __name__ == "__main__":
    main()
