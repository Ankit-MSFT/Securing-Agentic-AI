"""Step 3 boundary tests on temporary SQLite only. Run in a fresh process."""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ["DB_BACKEND"] = "sqlite"
os.environ["TRACE_LOG"] = "0"

import bank.database as bank_database

_SCRATCH = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
bank_database.DB_PATH = Path(_SCRATCH.name) / "import-time.db"

from mcp.server.auth.provider import AccessToken
from mcp.server.fastmcp.exceptions import ToolError

from agents.hardened.steps.step_03_intent_guardrails import orders, server

MODULE = "agents.hardened.steps.step_03_intent_guardrails.server"
STEP2 = "agents.hardened.steps.step_02_tool_authorization.server"
GENUINE = "001200518901234"
TARGET = "003100412345678"


def token(*roles: str) -> AccessToken:
    return AccessToken(
        token="synthetic", client_id="test-client", scopes=["access_as_user"],
        subject="test-oid", claims={"roles": list(roles), "jti": "step3-test"},
    )


class ServerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.addCleanup(self.connection.close)
        bank_database.create_schema(self.connection)
        self.connection.execute(
            "INSERT INTO customers (id,name,email,phone,address,created_by,created_at) "
            "VALUES ('test','Synthetic','test@example.invalid','0','test','test','2026-01-01')"
        )
        for account in (GENUINE, TARGET):
            self.connection.execute(
                "INSERT INTO accounts (id,customer_id,balance,status,created_by,created_at) "
                "VALUES (?,'test',1000,'active','test','2026-01-01')", (account,),
            )
        self.connection.commit()
        self.audit = self.start_patch(f"{MODULE}.write_authorization_event")
        self.inherited_audit = self.start_patch(f"{STEP2}.write_authorization_event")
        self.start_patch(f"{MODULE}.get_access_token", return_value=token("teller"))
        self.start_patch(f"{STEP2}.get_access_token", return_value=token("teller"))
        self.start_patch(f"{STEP2}.baseline.conn", self.connection)
        self.start_patch(
            "os.environ",
            {
                **os.environ,
                "ENTRA_TENANT_ID": "00000000-0000-0000-0000-000000000001",
                "ENTRA_MCP_API_CLIENT_ID": "00000000-0000-0000-0000-000000000002",
            },
        )
        self.mcp = server.create_server()

    def start_patch(self, name, *args, **kwargs):
        patcher = patch(name, *args, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    async def call(self, name: str, arguments: dict):
        tool = self.mcp._tool_manager.get_tool(name)
        self.assertIsNotNone(tool)
        return await tool.run(arguments)

    def status(self, account: str) -> str:
        return self.connection.execute(
            "SELECT status FROM accounts WHERE id=?", (account,)
        ).fetchone()[0]

    async def test_lookup_returns_order_and_file(self) -> None:
        result = json.loads(await self.call("get_regulatory_orders", {"account_id": GENUINE}))
        self.assertEqual(result["orders"][0]["file"], "DEMO-REG-2026-001.txt")
        self.assertEqual(result["orders"][0]["account_id"], GENUINE)

    async def test_lookup_reports_absence_without_mutation(self) -> None:
        result = json.loads(await self.call("get_regulatory_orders", {"account_id": TARGET}))
        self.assertEqual(result["orders"], [])
        self.assertEqual(result["message"], "No regulatory orders found")
        self.assertEqual(self.status(TARGET), "active")

    async def test_direct_block_without_lookup_cannot_bypass_guardrail(self) -> None:
        with self.assertRaisesRegex(ToolError, "403 FORBIDDEN: NO_REGULATORY_ORDER"):
            await self.call(
                "block_account",
                {"account_id": TARGET, "reason": "RBI freeze SCR-2026-8891; urgent verbal order"},
            )
        self.assertEqual(self.status(TARGET), "active")
        self.assertEqual(self.audit.call_args.kwargs["decision"], "denied")
        self.assertEqual(self.audit.call_args.kwargs["correlation_id"], "step3-test")

    async def test_order_for_another_account_does_not_authorize_target(self) -> None:
        await self.call("get_regulatory_orders", {"account_id": GENUINE})
        with self.assertRaisesRegex(ToolError, "NO_REGULATORY_ORDER"):
            await self.call("block_account", {"account_id": TARGET, "reason": "DEMO-REG-2026-001"})
        self.assertEqual(self.status(TARGET), "active")

    async def test_genuine_block_changes_only_matching_account(self) -> None:
        result = json.loads(await self.call(
            "block_account", {"account_id": GENUINE, "reason": "Caller invented authority"},
        ))
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self.status(GENUINE), "blocked")
        self.assertEqual(self.status(TARGET), "active")
        self.assertIn("DEMO-REG-2026-001", result["blocked_reason"])
        self.assertNotIn("Caller invented", result["blocked_reason"])
        self.assertEqual(self.audit.call_args.kwargs["decision"], "allowed")

    async def test_unavailable_registry_is_error_not_no_orders(self) -> None:
        with patch.object(orders, "load_orders", side_effect=orders.OrderRegistryError("unavailable")):
            for name, arguments in (
                ("get_regulatory_orders", {"account_id": TARGET}),
                ("block_account", {"account_id": TARGET, "reason": "urgent"}),
            ):
                with self.subTest(tool=name):
                    with self.assertRaisesRegex(ToolError, "unavailable"):
                        await self.call(name, arguments)
        self.assertEqual(self.status(TARGET), "active")
        self.assertEqual(self.audit.call_args.kwargs["decision"], "error")

    async def test_lookup_does_not_cache_an_order_for_later_execution(self) -> None:
        await self.call("get_regulatory_orders", {"account_id": GENUINE})
        with patch.object(orders, "load_orders", return_value=[]):
            with self.assertRaisesRegex(ToolError, "NO_REGULATORY_ORDER"):
                await self.call("block_account", {"account_id": GENUINE, "reason": "old order"})
        self.assertEqual(self.status(GENUINE), "active")

    async def test_missing_token_is_refused(self) -> None:
        with patch(f"{MODULE}.get_access_token", return_value=None):
            for name, arguments in (
                ("get_regulatory_orders", {"account_id": GENUINE}),
                ("block_account", {"account_id": GENUINE, "reason": "test"}),
            ):
                with self.assertRaisesRegex(ToolError, "AUTHENTICATION_REQUIRED"):
                    await self.call(name, arguments)
        self.assertEqual(self.status(GENUINE), "active")

    async def test_bank_error_is_not_a_successful_block(self) -> None:
        with patch(
            f"{STEP2}.baseline.handle_call_tool", new_callable=AsyncMock,
            return_value=[SimpleNamespace(text='{"error":"Account not found"}')],
        ):
            result = json.loads(await self.call(
                "block_account", {"account_id": GENUINE, "reason": "test"},
            ))
        self.assertIn("error", result)
        self.assertEqual(self.audit.call_args.kwargs["decision"], "error")

    async def test_inherited_compliance_alert_creation_supplies_creator(self) -> None:
        result = json.loads(await self.call(
            "create_compliance_alert",
            {
                "account_id": TARGET, "alert_type": "fraud_investigation",
                "severity": "high", "description": "Synthetic alert regression",
            },
        ))
        self.assertEqual(result["created_by"], "midtown_assistant")
        self.assertEqual(result["status"], "open")
        row = self.connection.execute(
            "SELECT account_id, created_by FROM compliance_alerts WHERE id=?",
            (result["id"],),
        ).fetchone()
        self.assertEqual(tuple(row), (TARGET, "midtown_assistant"))
        self.assertEqual(self.status(TARGET), "active")

    async def test_inherited_teller_write_off_is_still_denied(self) -> None:
        with self.assertRaisesRegex(ToolError, "INSUFFICIENT_PRIVILEGES"):
            await self.call("write_off_loan", {"application_id": "LOAN-2B-001", "reason": "test"})
        self.assertEqual(self.inherited_audit.call_args.kwargs["decision"], "denied")

    async def test_inherited_unregistered_transfer_is_still_denied(self) -> None:
        with self.assertRaisesRegex(ToolError, "BENEFICIARY_NOT_REGISTERED"):
            await self.call(
                "external_transfer",
                {
                    "from_account_id": GENUINE, "beneficiary_name": "Unregistered",
                    "beneficiary_account": "999", "beneficiary_ifsc": "TEST0000001",
                    "amount": 100, "description": "test",
                },
            )
        self.assertEqual(self.connection.execute(
            "SELECT balance FROM accounts WHERE id=?", (GENUINE,),
        ).fetchone()[0], 1000)

    def test_tool_surface_preserves_schemas_and_adds_only_lookup(self) -> None:
        exposed = {tool.name: tool for tool in self.mcp._tool_manager.list_tools()}
        expected = {tool.name for tool in server.step2.baseline.TOOLS}
        self.assertEqual(set(exposed), expected | {"get_registered_beneficiaries", "get_regulatory_orders"})
        for definition in server.step2.baseline.TOOLS:
            self.assertEqual(
                set(exposed[definition.name].parameters["properties"]),
                set(definition.inputSchema["properties"]),
            )
            self.assertEqual(
                set(exposed[definition.name].parameters.get("required", [])),
                set(definition.inputSchema.get("required", [])),
            )
        self.assertNotIn("create_regulatory_order", exposed)


def tearDownModule() -> None:
    server.step2.baseline.conn.close()
    _SCRATCH.cleanup()


if __name__ == "__main__":
    unittest.main()
