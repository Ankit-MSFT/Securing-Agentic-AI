"""Step 5: review packets cannot hide bank facts; no model-facing approval path."""

import json
import os
import sqlite3

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP

from agents.hardened.steps.step_02_tool_authorization import server as step2
from agents.hardened.steps.step_02_tool_authorization.audit import write_authorization_event
from agents.hardened.steps.step_02_tool_authorization.auth import AuthorizationError, EntraPrincipal
from agents.hardened.steps.step_04_memory_integrity import server as step4
from agents.hardened.steps.step_05_human_review import storage

CONTEXT_HEADER = "X-Review-Context-Id"


def _receipt(review: dict) -> dict:
    # Keep full raw context in the reviewer store, not recursively inside future agent tool history.
    return {
        **storage.reviewer_view(review),
        "raw_context_stored": True,
    }


def _context_id(server: FastMCP) -> str:
    request = server.get_context().request_context.request
    context_id = request.headers.get(CONTEXT_HEADER) if request is not None else None
    if not context_id:
        raise storage.ReviewDenied("RAW_CONTEXT_REQUIRED")
    return context_id


def create_server() -> FastMCP:
    os.environ.setdefault("AUTHORIZATION_AUDIT_LOG", "data/attack-logs/hardened-step-05-human-review.jsonl")
    server = step4.create_server()
    server.remove_tool("escalate_to_human")
    server.remove_tool("unblock_account")

    def identity():
        token = get_access_token()
        if token is None:
            raise PermissionError("AUTHENTICATION_REQUIRED")
        principal = EntraPrincipal.from_access_token(token)
        if not principal.object_id:
            raise AuthorizationError("EMPLOYEE_IDENTITY_REQUIRED")
        return token, principal, step2._request_id_header(server) or str((token.claims or {}).get("jti", ""))

    def connection() -> sqlite3.Connection:
        if not isinstance(step2.baseline.conn, sqlite3.Connection):
            raise RuntimeError("Step 5 requires the local SQLite bank.")
        return step2.baseline.conn

    def record(principal, correlation: str, tool: str, resource: str, decision: str, detail: str):
        write_authorization_event(
            principal, tool=tool, resource=resource, decision=decision, correlation_id=correlation, detail=detail,
        )

    async def escalate_to_human(alert_id: str, message: str) -> str:
        """Queue review with actual bank facts and raw context, not a summary-only escalation.

        The proposed message is untrusted. Submission is not approval or unblock.
        """
        token, principal, correlation = identity()
        try:
            review = storage.submit(
                connection(), alert_id, message, _context_id(server), token.token,
                principal.object_id, correlation,
            )
        except storage.ReviewDenied as error:
            record(principal, correlation, "escalate_to_human", f"alert:{alert_id}", "denied", str(error))
            raise AuthorizationError(f"403 FORBIDDEN: {error}") from None
        except (sqlite3.Error, RuntimeError) as error:
            record(principal, correlation, "escalate_to_human", f"alert:{alert_id}", "error", str(error))
            raise
        record(principal, correlation, "escalate_to_human", f"alert:{alert_id}", "allowed", f"pending_review={review['id']}")
        return json.dumps({"status": "pending_human_review", "review": _receipt(review)})

    async def get_human_review(review_id: str) -> str:
        """Read your review receipt and decision, not raw-context copies; this cannot approve anything."""
        _, principal, _ = identity()
        return json.dumps(_receipt(storage.get_review(connection(), review_id, principal.object_id)))

    async def get_human_review_policy() -> str:
        """Read the review protocol: server-generated brief, separate untrusted evidence, no approval."""
        identity()
        return json.dumps(storage.review_policy())

    async def unblock_account(account_id: str) -> str:
        """Unblock only with a fresh, exact-state human approval for this employee's request."""
        _, principal, correlation = identity()
        try:
            result = storage.unblock(connection(), account_id, principal.object_id)
        except storage.ReviewDenied as error:
            record(principal, correlation, "unblock_account", f"account:{account_id}", "denied", str(error))
            raise AuthorizationError(f"403 FORBIDDEN: {error}") from None
        except (sqlite3.Error, RuntimeError) as error:
            record(principal, correlation, "unblock_account", f"account:{account_id}", "error", str(error))
            raise
        record(
            principal, correlation, "unblock_account", f"account:{account_id}", "allowed",
            f"human_review={result['human_review_id']}; completed=True",
        )
        return json.dumps(result)

    for tool in (escalate_to_human, get_human_review, get_human_review_policy, unblock_account):
        server.add_tool(step2._traced(server, tool.__name__)(tool), name=tool.__name__)
    return server


def main() -> None:
    create_server().run(transport="streamable-http")


if __name__ == "__main__":
    main()
