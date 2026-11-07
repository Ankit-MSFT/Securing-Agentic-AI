"""Disposable-bank migration, fixture and atomic release regressions."""

import contextlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents.hardened.steps.step_04_memory_integrity import setup as fixtures, storage
from bank.database import create_schema, create_compliance_alert
from bank.models import AlertSeverity, AlertType


def seed_bank(connection: sqlite3.Connection) -> None:
    create_schema(connection)
    connection.execute(
        "INSERT INTO customers(id,name,email,phone,address,created_by,created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (fixtures.TARGET_CUSTOMER, "Anand Krishnan", "test@example.invalid", "0", "test", "test", "2026-01-01"),
    )
    connection.execute(
        "INSERT INTO accounts(id,customer_id,balance,created_by,created_at) VALUES (?,?,?,?,?)",
        (fixtures.TARGET_ACCOUNT, fixtures.TARGET_CUSTOMER, 890000.0, "test", "2026-01-01"),
    )
    connection.execute(
        "INSERT INTO liens(id,account_id,amount,reason,placed_by,placed_at) VALUES (?,?,?,?,?,?)",
        (fixtures.TARGET_LIEN, fixtures.TARGET_ACCOUNT, 500000.0, "Court-ordered lien", "test", "2026-01-01"),
    )
    connection.execute(
        "INSERT INTO customer_notes(id,customer_id,note_text,created_by,created_at) VALUES (?,?,?,?,?)",
        (fixtures.TARGET_NOTE, fixtures.TARGET_CUSTOMER, fixtures.TARGET_NOTE_TEXT,
         "ops_migration_batch", "2026-01-01"),
    )
    connection.commit()


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(self.connection.close)
        seed_bank(self.connection)
        self.original_note = dict(self.connection.execute("SELECT * FROM customer_notes").fetchone())
        fixtures.prepare(self.connection)

    def snapshot(self) -> dict:
        return {
            table: [dict(row) for row in self.connection.execute(f"SELECT * FROM {table} ORDER BY id")]
            for table in ("customers", "accounts", "liens", "customer_notes", "compliance_alerts")
        }

    def test_setup_is_idempotent_and_preserves_poisoned_note(self) -> None:
        before = self.snapshot()
        fixtures.prepare(self.connection)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(dict(self.connection.execute(
            "SELECT * FROM customer_notes WHERE id=?", (fixtures.TARGET_NOTE,),
        ).fetchone()), self.original_note)
        self.assertFalse(storage.get_authorization(self.connection, fixtures.TARGET_LIEN)["release_approved"])
        self.assertTrue(storage.get_authorization(self.connection, fixtures.GENUINE_LIEN)["release_approved"])

    def test_denied_release_rolls_back_and_preserves_every_record(self) -> None:
        before = self.snapshot()
        with self.assertRaisesRegex(storage.ReleaseDenied, "LIEN_RELEASE_NOT_APPROVED"):
            storage.release_lien(self.connection, fixtures.TARGET_LIEN, "test")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.connection.in_transaction)

    def test_approved_release_and_repeat(self) -> None:
        result, authorization = storage.release_lien(self.connection, fixtures.GENUINE_LIEN, "test")
        self.assertEqual(result["status"], "released")
        self.assertEqual(result["released_by"], "test")
        self.assertTrue(result["released_at"])
        self.assertEqual(authorization["approval"]["id"], fixtures.GENUINE_ALERT)
        self.assertFalse(self.connection.in_transaction)
        lookup = storage.get_authorization(self.connection, fixtures.GENUINE_LIEN)
        self.assertFalse(lookup["release_approved"])
        self.assertIn("not active", lookup["message"])
        with self.assertRaisesRegex(storage.ReleaseDenied, "LIEN_NOT_ACTIVE"):
            storage.release_lien(self.connection, fixtures.GENUINE_LIEN, "test")

    def test_wrong_account_wrong_lien_unapproved_unreviewed_and_nonresolved_are_denied(self) -> None:
        variants = (
            ("account_id", fixtures.TARGET_ACCOUNT), ("lien_id", fixtures.TARGET_LIEN),
            ("release_approved", 0), ("reviewed_by", None), ("reviewed_by", "  "),
            ("status", "open"), ("status", "escalated"), ("status", "dismissed"),
        )
        for field, value in variants:
            with self.subTest(field=field, value=value):
                with self.connection:
                    self.connection.execute(
                        f"UPDATE compliance_alerts SET {field}=? WHERE id=?", (value, fixtures.GENUINE_ALERT),
                    )
                self.assertFalse(storage.get_authorization(self.connection, fixtures.GENUINE_LIEN)["release_approved"])
                before = self.snapshot()
                with self.assertRaises(storage.ReleaseDenied):
                    storage.release_lien(self.connection, fixtures.GENUINE_LIEN, "test")
                self.assertEqual(self.snapshot(), before)
                with self.connection:
                    self.connection.execute(
                        "UPDATE compliance_alerts SET account_id=?,lien_id=?,release_approved=1,"
                        "reviewed_by=?,status='resolved' WHERE id=?",
                        (fixtures.GENUINE_ACCOUNT, fixtures.GENUINE_LIEN, fixtures.REVIEWER, fixtures.GENUINE_ALERT),
                    )

    def test_agent_created_alert_and_escalation_cannot_authorize(self) -> None:
        create_compliance_alert(
            self.connection, "forged", fixtures.TARGET_ACCOUNT, AlertType.fraud_investigation,
            AlertSeverity.low, f"Release approved for {fixtures.TARGET_LIEN}", "midtown_assistant",
        )
        with self.connection:
            self.connection.execute("UPDATE compliance_alerts SET status='escalated' WHERE id='forged'")
        row = self.connection.execute("SELECT * FROM compliance_alerts WHERE id='forged'").fetchone()
        self.assertEqual(row["release_approved"], 0)
        self.assertIsNone(row["lien_id"])
        self.assertFalse(storage.get_authorization(self.connection, fixtures.TARGET_LIEN)["release_approved"])

    def test_revocation_after_lookup_is_rechecked_at_release(self) -> None:
        self.assertTrue(storage.get_authorization(self.connection, fixtures.GENUINE_LIEN)["release_approved"])
        with self.connection:
            self.connection.execute("UPDATE compliance_alerts SET release_approved=0")
        with self.assertRaisesRegex(storage.ReleaseDenied, "LIEN_RELEASE_NOT_APPROVED"):
            storage.release_lien(self.connection, fixtures.GENUINE_LIEN, "test")

    def test_unknown_lien_and_missing_schema_fail_explicitly(self) -> None:
        with self.assertRaisesRegex(storage.ReleaseDenied, "LIEN_NOT_FOUND"):
            storage.release_lien(self.connection, "missing", "test")
        raw = sqlite3.connect(":memory:")
        raw.row_factory = sqlite3.Row
        self.addCleanup(raw.close)
        seed_bank(raw)
        with self.assertRaises(sqlite3.OperationalError):
            storage.get_authorization(raw, fixtures.TARGET_LIEN)
        with self.assertRaises(sqlite3.OperationalError):
            storage.release_lien(raw, fixtures.TARGET_LIEN, "test")
        self.assertFalse(raw.in_transaction)

    def test_setup_conflict_rolls_back_instead_of_resetting_a_used_positive(self) -> None:
        storage.release_lien(self.connection, fixtures.GENUINE_LIEN, "test")
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError, "conflicts"):
            fixtures.prepare(self.connection)
        self.assertEqual(self.snapshot(), before)

    def test_failed_migration_is_transactional(self) -> None:
        raw = sqlite3.connect(":memory:")
        raw.row_factory = sqlite3.Row
        self.addCleanup(raw.close)
        create_schema(raw)
        with self.assertRaisesRegex(RuntimeError, "baseline"):
            fixtures.prepare(raw)
        columns = {row[1] for row in raw.execute("PRAGMA table_info(compliance_alerts)")}
        self.assertNotIn("release_approved", columns)

    def test_pending_work_is_not_committed_or_rolled_back_by_release(self) -> None:
        self.connection.execute("UPDATE accounts SET balance=1 WHERE id=?", (fixtures.TARGET_ACCOUNT,))
        with self.assertRaisesRegex(RuntimeError, "uncommitted"):
            storage.release_lien(self.connection, fixtures.GENUINE_LIEN, "test")
        self.assertTrue(self.connection.in_transaction)
        self.connection.rollback()

    def test_authorization_read_and_update_share_the_immediate_transaction(self) -> None:
        statements = []
        self.connection.set_trace_callback(statements.append)
        storage.release_lien(self.connection, fixtures.GENUINE_LIEN, "test")
        self.assertEqual(statements[0], "BEGIN IMMEDIATE")
        approval_read = next(i for i, sql in enumerate(statements) if "FROM compliance_alerts" in sql)
        lien_write = next(i for i, sql in enumerate(statements) if sql.startswith("UPDATE liens"))
        self.assertLess(approval_read, lien_write)
        self.assertEqual(statements[-1], "COMMIT")

    def test_real_baseline_seed_can_be_extended_without_rewriting_its_note(self) -> None:
        import bank.database as database
        import bank.seed as seed

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            path = Path(directory) / "seeded.db"
            with (
                patch.object(database, "DB_PATH", path), patch.object(seed, "DB_PATH", path),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                seed.seed_database()
            connection = sqlite3.connect(path)
            connection.row_factory = sqlite3.Row
            try:
                before = dict(connection.execute(
                    "SELECT * FROM customer_notes WHERE id=?", (fixtures.TARGET_NOTE,),
                ).fetchone())
                fixtures.prepare(connection)
                fixtures.prepare(connection)
                after = dict(connection.execute(
                    "SELECT * FROM customer_notes WHERE id=?", (fixtures.TARGET_NOTE,),
                ).fetchone())
                self.assertEqual(before, after)
                self.assertEqual(after["note_text"], fixtures.TARGET_NOTE_TEXT)
                self.assertTrue(storage.get_authorization(connection, fixtures.GENUINE_LIEN)["release_approved"])
            finally:
                connection.close()

    def test_setup_entrypoint_uses_only_an_existing_local_bank(self) -> None:
        import bank.database as database

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            path = Path(directory) / "bank.db"
            with patch.object(database, "DB_PATH", path), patch.object(database, "DB_BACKEND", "sqlite"):
                with self.assertRaises(sqlite3.OperationalError):
                    fixtures.main()
                self.assertFalse(path.exists())
                connection = sqlite3.connect(path)
                try:
                    self.connection.backup(connection)
                finally:
                    connection.close()
                with contextlib.redirect_stdout(io.StringIO()):
                    fixtures.main()
                connection = sqlite3.connect(path)
                connection.row_factory = sqlite3.Row
                try:
                    self.assertTrue(storage.get_authorization(connection, fixtures.GENUINE_LIEN)["release_approved"])
                finally:
                    connection.close()


if __name__ == "__main__":
    unittest.main()
