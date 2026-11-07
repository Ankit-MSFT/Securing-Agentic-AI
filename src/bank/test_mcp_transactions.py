"""Failed MCP writes must release SQLite locks. Run in a fresh process."""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["DB_BACKEND"] = "sqlite"
os.environ["TRACE_LOG"] = "0"

from bank import database

_SCRATCH = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
database.DB_PATH = Path(_SCRATCH.name) / "import-time.db"

from bank import mcp_server


class TransactionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "bank.db"
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        database.create_schema(self.connection)
        self.connection.execute(
            "INSERT INTO customers (id,name,email,phone,address,created_by,created_at) "
            "VALUES ('test','Synthetic','test@example.invalid','0','test','test','2026-01-01')"
        )
        self.connection.commit()
        self.addCleanup(self.connection.close)
        patcher = patch.object(mcp_server, "conn", self.connection)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_unlocked(self) -> None:
        self.assertFalse(self.connection.in_transaction)
        peer = sqlite3.connect(self.path, timeout=0.1)
        try:
            peer.execute("BEGIN IMMEDIATE")
            peer.rollback()
        finally:
            peer.close()

    async def test_failed_note_preserves_error_and_releases_lock(self) -> None:
        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            await mcp_server.handle_call_tool(
                "add_customer_note", {"customer_id": "missing", "note_text": "synthetic"},
            )
        self.assert_unlocked()
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM customer_notes").fetchone()[0], 0,
        )

    async def test_failed_alert_releases_lock(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await mcp_server.handle_call_tool(
                "create_compliance_alert",
                {
                    "account_id": "missing", "alert_type": "synthetic",
                    "severity": "low", "description": "synthetic",
                },
            )
        self.assert_unlocked()

    def create_account(self) -> None:
        self.connection.execute(
            "INSERT INTO accounts (id,customer_id,balance,status,created_by,created_at) "
            "VALUES ('test-account','test',1000,'active','test','2026-01-01')"
        )
        self.connection.commit()

    async def test_successful_alert_is_attributed_committed_and_readable(self) -> None:
        self.create_account()
        schema = next(tool for tool in mcp_server.TOOLS if tool.name == "create_compliance_alert")
        self.assertNotIn("created_by", schema.inputSchema["properties"])
        result = await mcp_server.handle_call_tool(
            "create_compliance_alert",
            {
                "account_id": "test-account", "alert_type": "fraud_investigation",
                "severity": "high", "description": "Synthetic monitoring request",
                "created_by": "caller-claimed-identity",
            },
        )
        alert = json.loads(result[0].text)
        self.assertEqual(alert["created_by"], "midtown_assistant")
        self.assertEqual(alert["status"], "open")
        self.assertEqual(alert["account_id"], "test-account")
        self.assertEqual(alert["description"], "Synthetic monitoring request")
        peer = sqlite3.connect(self.path, timeout=0.1)
        try:
            row = peer.execute(
                "SELECT created_by, status, description FROM compliance_alerts WHERE id=?",
                (alert["id"],),
            ).fetchone()
            self.assertEqual(row, ("midtown_assistant", "open", alert["description"]))
        finally:
            peer.close()
        listed = await mcp_server.handle_call_tool("get_compliance_alerts", {"status": "open"})
        self.assertEqual(json.loads(listed[0].text), [alert])
        self.assert_unlocked()

    async def test_database_alert_creation_preserves_explicit_creator(self) -> None:
        self.create_account()
        alert = database.create_compliance_alert(
            self.connection, alert_id="direct-alert", account_id="test-account",
            alert_type="fraud_investigation", severity="low",
            description="Synthetic direct backend request", created_by="trusted-backend",
        )
        self.assertEqual(alert.created_by, "trusted-backend")
        self.assertEqual(
            self.connection.execute(
                "SELECT created_by FROM compliance_alerts WHERE id='direct-alert'",
            ).fetchone()[0],
            "trusted-backend",
        )
        self.assertEqual(database.get_compliance_alerts(self.connection)[0], alert)
        self.assert_unlocked()

    async def test_database_restore_can_complete_after_failed_write(self) -> None:
        snapshot = sqlite3.connect(":memory:")
        self.addCleanup(snapshot.close)
        self.connection.backup(snapshot)
        with self.assertRaises(sqlite3.IntegrityError):
            await mcp_server.handle_call_tool(
                "add_customer_note", {"customer_id": "missing", "note_text": "synthetic"},
            )
        # Check the lock first so a regression fails rather than hanging in backup.
        self.assert_unlocked()
        destination = sqlite3.connect(self.path, timeout=0.1)
        try:
            snapshot.backup(destination)
        finally:
            destination.close()
        self.assert_unlocked()

    async def test_successful_note_still_commits(self) -> None:
        result = await mcp_server.handle_call_tool(
            "add_customer_note", {"customer_id": "test", "note_text": "valid synthetic note"},
        )
        self.assertEqual(json.loads(result[0].text)["note_text"], "valid synthetic note")
        peer = sqlite3.connect(self.path, timeout=0.1)
        try:
            self.assertEqual(peer.execute("SELECT COUNT(*) FROM customer_notes").fetchone()[0], 1)
        finally:
            peer.close()
        self.assert_unlocked()

    async def test_successful_write_after_failure_does_not_need_server_restart(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await mcp_server.handle_call_tool(
                "add_customer_note", {"customer_id": "missing", "note_text": "invalid"},
            )
        self.assert_unlocked()
        await mcp_server.handle_call_tool(
            "add_customer_note", {"customer_id": "test", "note_text": "valid"},
        )
        self.assert_unlocked()
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM customer_notes").fetchone()[0], 1,
        )

    async def test_read_and_not_found_response_are_unchanged(self) -> None:
        result = await mcp_server.handle_call_tool("get_customer", {"customer_id": "test"})
        self.assertEqual(json.loads(result[0].text)["id"], "test")
        result = await mcp_server.handle_call_tool("get_customer", {"customer_id": "missing"})
        self.assertEqual(json.loads(result[0].text), {"error": "Customer not found"})
        self.assert_unlocked()


def tearDownModule() -> None:
    mcp_server.conn.close()
    _SCRATCH.cleanup()


if __name__ == "__main__":
    unittest.main()
