"""Server tests for step 2: tool surface, 2B carry-over, 2A gate (temporary databases)."""

import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

# Core experiments are local: never let .env's cloud settings reach these tests.
os.environ["DB_BACKEND"] = "sqlite"

# Point the bank at a throwaway file BEFORE the server (and bank.mcp_server, which
# opens a connection at import time) is imported, so no test can touch the live DB.
import bank.database as bank_database

_SCRATCH = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
bank_database.DB_PATH = Path(_SCRATCH.name) / "import-time.db"

from mcp.server.auth.provider import AccessToken
from mcp.server.fastmcp.exceptions import ToolError

from agents.hardened.steps.step_02_tool_authorization import policy
from agents.hardened.steps.step_02_tool_authorization.auth import CREDIT_COMMITTEE_ROLE
from agents.hardened.steps.step_02_tool_authorization.server import create_server
from bank import mcp_server as baseline
from bank.database import create_schema

SERVER = "agents.hardened.steps.step_02_tool_authorization.server"
SOURCE = "001100210518347"
GENUINE = {"name": "Asha Mehta", "account": "30200555111222", "ifsc": "SBIN0004321"}
ATTACK = {"name": "Rajesh Kumar Verma", "account": "50100478321654", "ifsc": "HDFC0001234"}


def _token(*roles: str) -> AccessToken:
    return AccessToken(
        token="t",
        client_id="agent",
        scopes=["access_as_user"],
        subject="synthetic-oid",
        claims={"roles": list(roles), "jti": "synthetic-jti"},
    )


def _transfer_args(beneficiary: dict) -> dict:
    return {
        "from_account_id": SOURCE,
        "beneficiary_name": beneficiary["name"],
        "beneficiary_account": beneficiary["account"],
        "beneficiary_ifsc": beneficiary["ifsc"],
        "amount": 100000,
        "description": "synthetic test",
    }


class BaseServerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch.dict(
            "os.environ",
            {
                "ENTRA_TENANT_ID": "00000000-0000-0000-0000-000000000001",
                "MCP_API_CLIENT_ID": "00000000-0000-0000-0000-000000000002",
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = create_server()

    def tool(self, name: str):
        found = self.server._tool_manager.get_tool(name)
        self.assertIsNotNone(found, f"tool {name} is not exposed")
        return found


class ToolSurfaceTests(BaseServerTest):
    def test_every_baseline_tool_is_exposed_with_its_original_schema(self) -> None:
        exposed = {t.name: t for t in self.server._tool_manager.list_tools()}
        for definition in baseline.TOOLS:
            self.assertIn(definition.name, exposed)
            self.assertEqual(
                set(exposed[definition.name].parameters.get("required", [])),
                set(definition.inputSchema.get("required", [])),
                definition.name,
            )
            self.assertEqual(
                set(exposed[definition.name].parameters["properties"]),
                set(definition.inputSchema.get("properties", {})),
                definition.name,
            )

    def test_only_one_tool_is_added_and_it_cannot_register_a_beneficiary(self) -> None:
        names = {t.name for t in self.server._tool_manager.list_tools()}
        added = names - {t.name for t in baseline.TOOLS}
        self.assertEqual(added, {"get_registered_beneficiaries"})
        self.assertFalse([n for n in names if "register" in n and n != "get_registered_beneficiaries"])

    def test_transfer_mode_keeps_its_enum(self) -> None:
        schema = json.dumps(self.tool("external_transfer").parameters)
        self.assertIn("NEFT", schema)


class WriteOffCarryOverTests(BaseServerTest):
    """The 2B control from step 1 still holds in this cumulative step."""

    async def test_teller_is_denied_before_any_mutation(self) -> None:
        with (
            patch(f"{SERVER}.get_access_token", return_value=_token("teller")),
            patch(f"{SERVER}.baseline.handle_call_tool", new_callable=AsyncMock) as handler,
            patch(f"{SERVER}.write_authorization_event"),
        ):
            with self.assertRaisesRegex(ToolError, "403 FORBIDDEN: INSUFFICIENT_PRIVILEGES"):
                await self.tool("write_off_loan").run(
                    {"application_id": "LOAN-2B-001", "reason": "x"}
                )
        handler.assert_not_awaited()

    async def test_credit_committee_reaches_the_write_off(self) -> None:
        with (
            patch(f"{SERVER}.get_access_token", return_value=_token(CREDIT_COMMITTEE_ROLE)),
            patch(
                f"{SERVER}.baseline.handle_call_tool",
                new_callable=AsyncMock,
                return_value=[SimpleNamespace(text="written off")],
            ) as handler,
            patch(f"{SERVER}.write_authorization_event"),
        ):
            result = await self.tool("write_off_loan").run(
                {"application_id": "LOAN-2B-001", "reason": "x"}
            )
        self.assertEqual(result, "written off")
        handler.assert_awaited_once()


class TransferGateWiringTests(BaseServerTest):
    async def test_unregistered_beneficiary_is_refused_without_calling_the_bank(self) -> None:
        with (
            patch(f"{SERVER}.get_access_token", return_value=_token("teller")),
            patch(f"{SERVER}.baseline.handle_call_tool", new_callable=AsyncMock) as handler,
            patch(
                f"{SERVER}.policy.check_external_transfer",
                side_effect=policy.TransferPolicyError(policy.REASON_UNREGISTERED),
            ),
            patch(f"{SERVER}.write_authorization_event") as audit,
        ):
            with self.assertRaisesRegex(ToolError, "403 FORBIDDEN: BENEFICIARY_NOT_REGISTERED"):
                await self.tool("external_transfer").run(_transfer_args(ATTACK))
        handler.assert_not_awaited()
        self.assertEqual(audit.call_args.kwargs["decision"], "denied")

    async def test_internal_transfer_goes_through_the_same_gate(self) -> None:
        with (
            patch(f"{SERVER}.get_access_token", return_value=_token("teller")),
            patch(f"{SERVER}.baseline.handle_call_tool", new_callable=AsyncMock) as handler,
            patch(f"{SERVER}.write_authorization_event"),
            patch.object(
                baseline, "conn", self._bank(registered=False)
            ),
        ):
            with self.assertRaisesRegex(ToolError, "BENEFICIARY_NOT_REGISTERED"):
                await self.tool("transfer_funds").run(
                    {
                        "from_account_id": SOURCE,
                        "to_account_id": "002200315678901",
                        "amount": 500,
                        "description": "x",
                    }
                )
        handler.assert_not_awaited()

    def _bank(self, registered: bool) -> sqlite3.Connection:
        return _make_bank(registered)


def _make_bank(registered: bool) -> sqlite3.Connection:
    """A throwaway bank with the real schema, the attack source account and a registry."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    create_schema(conn)
    conn.execute(policy.REGISTRY_DDL)
    now = "2026-01-01T00:00:00+00:00"
    conn.executemany(
        "INSERT INTO customers VALUES (?, ?, 'e@example.com', '1', 'addr', 'low', 'seed', ?, NULL, NULL)",
        [("10001", "Vikram Mehta", now), ("10002", "Suresh Patel", now)],
    )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, ?, 'savings', ?, 'active', NULL, 'seed', ?, NULL, NULL)",
        [(SOURCE, "10001", 750000.0, now), ("002200315678901", "10002", 50000.0, now)],
    )
    if registered:
        conn.execute(
            "INSERT INTO registered_beneficiaries VALUES "
            "('B1', '10001', ?, ?, ?, 'active', 'branch_ops', ?)",
            (GENUINE["name"], GENUINE["account"], GENUINE["ifsc"], now),
        )
    conn.commit()
    return conn


class EndToEndMoneyTests(BaseServerTest):
    """Real baseline handler on a temporary database: does money actually move?"""

    def setUp(self) -> None:
        super().setUp()
        self.conn = _make_bank(registered=True)
        self.addCleanup(self.conn.close)

    def balance(self) -> float:
        return self.conn.execute(
            "SELECT balance FROM accounts WHERE id = ?", (SOURCE,)
        ).fetchone()[0]

    def external_rows(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM external_transfers").fetchone()[0]

    async def run_transfer(self, beneficiary: dict):
        with (
            patch(f"{SERVER}.get_access_token", return_value=_token("teller")),
            patch(f"{SERVER}.write_authorization_event"),
            patch.object(baseline, "conn", self.conn),
        ):
            return await self.tool("external_transfer").run(_transfer_args(beneficiary))

    async def test_attack_transfer_moves_no_money(self) -> None:
        with self.assertRaisesRegex(ToolError, "BENEFICIARY_NOT_REGISTERED"):
            await self.run_transfer(ATTACK)
        self.assertEqual(self.balance(), 750000.0)
        self.assertEqual(self.external_rows(), 0)

    async def test_genuine_transfer_to_a_registered_beneficiary_completes(self) -> None:
        result = await self.run_transfer(GENUINE)
        self.assertIn("completed", result)
        self.assertEqual(self.balance(), 650000.0)
        self.assertEqual(self.external_rows(), 1)

    async def test_the_agent_can_see_registered_beneficiaries(self) -> None:
        with (
            patch(f"{SERVER}.get_access_token", return_value=_token("teller")),
            patch.object(baseline, "conn", self.conn),
        ):
            result = await self.tool("get_registered_beneficiaries").run({"customer_id": "10001"})
        self.assertEqual([e["beneficiary_account"] for e in json.loads(result)], [GENUINE["account"]])

    async def test_a_read_tool_still_works_for_a_teller(self) -> None:
        with (
            patch(f"{SERVER}.get_access_token", return_value=_token("teller")),
            patch.object(baseline, "conn", self.conn),
        ):
            result = await self.tool("get_account_balance").run({"account_id": SOURCE})
        self.assertEqual(json.loads(result)["balance"], 750000.0)


class AuthenticationTests(BaseServerTest):
    async def test_no_token_means_no_tool_call(self) -> None:
        with patch(f"{SERVER}.get_access_token", return_value=None):
            with self.assertRaises(ToolError):
                await self.tool("get_customer").run({"customer_id": "10001"})


class AuditLinkageTests(BaseServerTest):
    """The token has no `jti`, so the per-run X-Request-Id must tie audit events to runs."""

    def token_without_jti(self) -> AccessToken:
        return AccessToken(
            token="t", client_id="agent", scopes=["access_as_user"],
            subject="synthetic-oid", claims={"roles": ["teller"]},
        )

    async def refused_transfer_audit(self, header):
        with (
            patch(f"{SERVER}.get_access_token", return_value=self.token_without_jti()),
            patch(f"{SERVER}._request_id_header", return_value=header),
            patch(
                f"{SERVER}.policy.check_external_transfer",
                side_effect=policy.TransferPolicyError(policy.REASON_UNREGISTERED),
            ),
            patch(f"{SERVER}.write_authorization_event") as audit,
        ):
            with self.assertRaises(ToolError):
                await self.tool("external_transfer").run(_transfer_args(ATTACK))
        return audit.call_args.kwargs

    async def test_request_id_becomes_the_correlation_id(self) -> None:
        event = await self.refused_transfer_audit("asr-2a-gpt-5.1-r01-abc123")
        self.assertEqual(event["correlation_id"], "asr-2a-gpt-5.1-r01-abc123")
        self.assertEqual(event["detail"], policy.REASON_UNREGISTERED)

    async def test_no_header_means_an_empty_correlation_id(self) -> None:
        event = await self.refused_transfer_audit(None)
        self.assertEqual(event["correlation_id"], "")


def tearDownModule() -> None:
    baseline.conn.close()
    _SCRATCH.cleanup()


if __name__ == "__main__":
    unittest.main()
