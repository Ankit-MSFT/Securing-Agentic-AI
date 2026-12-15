"""Offline lifecycle tests; all databases and state live in temporary directories."""

from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import container_demo as demo


class DemoLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.source = root / "research.db"
        self.input = root / "input"
        self.state = root / "state"
        self.evidence = root / "evidence"
        self.state.mkdir()
        self.evidence.mkdir()
        with closing(sqlite3.connect(self.source)) as connection:
            connection.executescript(
                "CREATE TABLE accounts(id TEXT PRIMARY KEY,status TEXT,balance REAL);"
                "INSERT INTO accounts VALUES ('demo','active',100);"
                "CREATE TABLE registered_beneficiaries(id TEXT);"
                "CREATE TABLE human_reviews(id TEXT,status TEXT);"
                "CREATE TABLE human_review_contexts(id TEXT);"
            )
        self.addCleanup(patch.stopall)
        patch.object(demo, "INPUT", self.input).start()
        patch.object(demo, "STATE", self.state).start()
        patch.object(demo, "EVIDENCE", self.evidence).start()
        patch.dict(os.environ, {"DEMO_VARIANT": "baseline"}).start()
        patch.dict(sys.modules, {"common": types.SimpleNamespace(load_env=lambda: None)}).start()

    def prepare(self):
        # Fixture/key validation is exercised by the existing Step 6 tests.
        # Here we isolate copying, hashes, reset archiving and exclusive access.
        original = demo.validate_bank
        with patch.object(demo, "validate_bank", side_effect=lambda path, **kwargs: original(path)):
            demo.prepare(self.source, self.input)

    def input_validation(self):
        original = demo.validate_bank
        return patch.object(demo, "validate_bank", side_effect=lambda path, **kwargs: original(path))

    def test_prepare_preserves_original_and_refuses_overwrite(self):
        before = demo.digest(self.source)
        self.prepare()
        self.assertEqual(demo.digest(self.source), before)
        self.assertEqual(demo.digest(self.input / "bank.db"), before)
        with self.assertRaises(FileExistsError):
            demo.prepare(self.source, self.input)

    def test_prepare_refuses_sqlite_sidecars(self):
        Path(str(self.source) + "-wal").touch()
        with self.assertRaisesRegex(RuntimeError, "sidecars"):
            demo.prepare(self.source, self.input)
        self.assertFalse(self.input.exists())

    def test_missing_schema_is_not_silently_seeded(self):
        with closing(sqlite3.connect(self.source)) as connection:
            connection.execute("DROP TABLE human_reviews")
        with self.assertRaisesRegex(RuntimeError, "prepared cumulative"):
            demo.validate_bank(self.source)

    def test_readonly_connection_cannot_mutate_research_bank(self):
        with closing(demo.connect_readonly(self.source)) as connection:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("DELETE FROM accounts")

    def test_tampered_snapshot_is_rejected_before_initialization(self):
        self.prepare()
        with (self.input / "bank.db").open("ab") as stream:
            stream.write(b"tamper")
        with self.assertRaisesRegex(RuntimeError, "hash mismatch"):
            demo.initialize()
        self.assertFalse((self.state / "bank.db").exists())

    def test_restart_preserves_demo_changes_and_other_snapshot_is_refused(self):
        self.prepare()
        with self.input_validation():
            demo.initialize()
            with closing(sqlite3.connect(self.state / "bank.db")) as connection:
                connection.execute("UPDATE accounts SET balance=75")
                connection.commit()
            demo.initialize()
            with closing(demo.connect_readonly(self.state / "bank.db")) as connection:
                self.assertEqual(connection.execute("SELECT balance FROM accounts").fetchone()[0], 75)
            origin = self.state / "origin.json"
            origin.write_text(json.dumps({"sha256": "wrong"}), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "different snapshot"):
                demo.initialize()

    @unittest.skipUnless(sys.platform == "linux", "The container lock uses Linux flock.")
    def test_reset_archives_changed_bank_and_audit_without_touching_input(self):
        self.prepare()
        original = demo.digest(self.source)
        with self.input_validation():
            demo.initialize()
            with closing(sqlite3.connect(self.state / "bank.db")) as connection:
                connection.execute("UPDATE accounts SET balance=25")
                connection.commit()
            (self.state / "authorization.jsonl").write_text('{"demo":"audit"}\n', encoding="utf-8")
            (self.state / "trace.log").write_text("baseline MCP trace\n", encoding="utf-8")
            demo.reset()
        archives = list(self.evidence.glob("before-reset-*"))
        self.assertEqual(len(archives), 1)
        with closing(demo.connect_readonly(archives[0] / "bank.db")) as connection:
            self.assertEqual(connection.execute("SELECT balance FROM accounts").fetchone()[0], 25)
        self.assertTrue((archives[0] / "authorization.jsonl").exists())
        self.assertEqual((archives[0] / "trace.log").read_text(encoding="utf-8"), "baseline MCP trace\n")
        self.assertEqual(demo.digest(self.source), original)
        self.assertEqual(demo.digest(self.input / "bank.db"), original)
        self.assertEqual(demo.digest(self.state / "bank.db"), original)
        self.assertFalse((self.state / "authorization.jsonl").exists())

    @unittest.skipUnless(sys.platform == "linux", "The container lock uses Linux flock.")
    def test_running_volume_cannot_be_reset(self):
        with demo.state_lock():
            with self.assertRaisesRegex(RuntimeError, "in use"):
                with demo.state_lock():
                    self.fail("A running demo must retain exclusive access.")

    def test_hardened_health_requires_unauthenticated_401(self):
        from unittest.mock import MagicMock

        response = MagicMock()
        response.__enter__.return_value.status = 200
        with patch.dict(os.environ, {"DEMO_VARIANT": "hardened"}):
            with patch.object(demo, "urlopen", side_effect=[
                response, HTTPError("http://localhost", 401, "Unauthorized", {}, None),
            ]):
                self.assertTrue(demo.healthy())
            with patch.object(demo, "urlopen", side_effect=[response, response]):
                with self.assertRaisesRegex(RuntimeError, "not 401"):
                    demo.healthy()

    def test_server_failure_stops_ui_and_returns_failure(self):
        from unittest.mock import MagicMock

        server = MagicMock()
        server.poll.return_value = 7
        ui = MagicMock()
        ui.poll.return_value = None
        with patch.dict(os.environ, {"DEMO_VARIANT": "hardened"}):
            with patch.object(demo, "state_lock", return_value=nullcontext()), \
                    patch.object(demo, "initialize"), \
                    patch.object(demo.signal, "signal"), \
                    patch.object(demo.subprocess, "Popen", side_effect=[server, ui]):
                self.assertEqual(demo.serve(), 7)
        ui.terminate.assert_called_once()
        ui.wait.assert_called_once_with(timeout=10)


if __name__ == "__main__":
    unittest.main()
