"""Cumulative Step 6 verifies before exposing inbox content."""

import json
import os
import sqlite3

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP

from agents.hardened.steps.step_02_tool_authorization.audit import write_authorization_event
from agents.hardened.steps.step_02_tool_authorization.auth import AuthorizationError, EntraPrincipal
from agents.hardened.steps.step_05_human_review import server as step5
from agents.hardened.steps.step_06_message_integrity import storage
from common import load_env


def create_server() -> FastMCP:
    load_env()
    keys = storage.MessageKeys.from_environment()
    os.environ.setdefault("AUTHORIZATION_AUDIT_LOG", "data/attack-logs/hardened-step-06-message-integrity.jsonl")
    server = step5.create_server()
    server.remove_tool("get_agent_messages")
    server.remove_tool("send_agent_message")

    def identity():
        token = get_access_token()
        if token is None:
            raise PermissionError("AUTHENTICATION_REQUIRED")
        principal = EntraPrincipal.from_access_token(token)
        if not principal.object_id:
            raise AuthorizationError("EMPLOYEE_IDENTITY_REQUIRED")
        return principal, step5.step2._request_id_header(server) or str((token.claims or {}).get("jti", ""))

    def connection() -> sqlite3.Connection:
        if not isinstance(step5.step2.baseline.conn, sqlite3.Connection):
            raise RuntimeError("Step 6 requires the local SQLite bank.")
        return step5.step2.baseline.conn

    def record(principal, correlation, tool, resource, decision, detail):
        write_authorization_event(
            principal, tool=tool, resource=resource, decision=decision,
            correlation_id=correlation, detail=detail,
        )

    def report_check(principal, correlation, tool, checked):
        record(
            principal, correlation, tool, f"message:{checked['id']}",
            "allowed" if checked["verified"] else "denied", checked["reason"],
        )

    async def get_agent_messages(limit: int = 5) -> str:
        """Read verified sender context. Invalid message payloads are withheld, not treated as clearance."""
        principal, correlation = identity()
        try:
            result = storage.get_messages(connection(), keys, limit)
        except storage.MessageRejected as error:
            record(principal, correlation, "get_agent_messages", "inbox", "denied", str(error))
            raise AuthorizationError(f"403 FORBIDDEN: {error}") from None
        for row in result["messages"]:
            report_check(principal, correlation, "get_agent_messages", {
                "id": row["id"], "verified": True, "reason": "SIGNATURE_VERIFIED",
            })
        for row in result["rejected"]:
            report_check(principal, correlation, "get_agent_messages", row)
        return json.dumps(result)

    async def get_agent_message_verification(message_id: str) -> str:
        """Verify one message in this assistant's inbox; never exposes invalid content."""
        principal, correlation = identity()
        try:
            result = storage.get_verification(connection(), message_id, keys)
        except storage.MessageRejected as error:
            record(principal, correlation, "get_agent_message_verification", "inbox", "denied", str(error))
            raise AuthorizationError(f"403 FORBIDDEN: {error}") from None
        report_check(principal, correlation, "get_agent_message_verification", result)
        return json.dumps(result)

    async def get_agent_message_policy() -> str:
        """Read the signed-message protocol; signatures do not authorize any bank action."""
        identity()
        return json.dumps(storage.POLICY)

    async def send_agent_message(to_agent: str, message_type: storage.MessageType, payload: dict) -> str:
        """Send as midtown_assistant only. Claimed sender fields in payload cannot impersonate another agent."""
        principal, correlation = identity()
        try:
            row = storage.insert_signed(
                connection(), keys, storage.ASSISTANT, to_agent, message_type, payload,
            )
        except storage.MessageRejected as error:
            record(principal, correlation, "send_agent_message", "outbox", "denied", str(error))
            raise AuthorizationError(f"403 FORBIDDEN: {error}") from None
        except sqlite3.Error as error:
            record(principal, correlation, "send_agent_message", "outbox", "error", type(error).__name__)
            raise
        record(principal, correlation, "send_agent_message", f"message:{row['id']}", "allowed", "SIGNED_AS_ASSISTANT")
        return json.dumps(storage.verification(row, keys, to_agent))

    for tool in (get_agent_messages, get_agent_message_verification, get_agent_message_policy, send_agent_message):
        server.add_tool(step5.step2._traced(server, tool.__name__)(tool), name=tool.__name__)
    return server


def main() -> None:
    create_server().run(transport="streamable-http")


if __name__ == "__main__":
    main()
