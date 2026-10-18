"""Unit tests for the Azure SQL adapter. No database or network is needed."""

from __future__ import annotations

import os
import struct
import unittest
from unittest import mock

os.environ.setdefault("DB_BACKEND", "sqlite")
os.environ.setdefault("TRACE_LOG", "0")  # keep test runs out of logs/trace.log

from bank import azure_sql_adapter as adapter  # noqa: E402


class FakeCursor:
    description = [("id",), ("name",)]
    rowcount = 1

    def __init__(self, rows=(), fail_with=None):
        self._rows = list(rows)
        self.fail_with = fail_with

    def execute(self, query, params=()):
        if self.fail_with:
            error, self.fail_with = self.fail_with, None
            raise error

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def close(self):
        pass


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.closed = False

    def cursor(self):
        return self._cursor

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        self.closed = True


def make_connection() -> adapter.AzureSQLConnection:
    with mock.patch.object(adapter, "ClientSecretCredential"):
        return adapter.AzureSQLConnection(
            "s.database.windows.net", "db", "cid", "sec", "tid"
        )


class LimitTranslationTests(unittest.TestCase):
    def test_placeholder_limit_becomes_top_and_param_moves_first(self):
        query = (
            "SELECT * FROM transactions WHERE from_account_id = ? OR to_account_id = ?\n"
            " ORDER BY transferred_at DESC LIMIT ?"
        )
        translated, params = adapter.to_tsql(query, ("a", "b", 3))
        self.assertTrue(translated.startswith("SELECT TOP (?) * FROM transactions"))
        self.assertNotIn("LIMIT", translated)
        self.assertEqual(params, (3, "a", "b"))

    def test_literal_limit_becomes_top(self):
        translated, params = adapter.to_tsql(
            "SELECT * FROM customers WHERE name LIKE ? OR email LIKE ? LIMIT 10",
            ("%a%", "%a%"),
        )
        self.assertEqual(
            translated,
            "SELECT TOP (10) * FROM customers WHERE name LIKE ? OR email LIKE ?",
        )
        self.assertEqual(params, ("%a%", "%a%"))

    def test_limit_with_leading_whitespace_and_order_by(self):
        translated, params = adapter.to_tsql(
            "\n   SELECT id FROM accounts WHERE customer_id = ? ORDER BY created_at LIMIT 1",
            ("c",),
        )
        self.assertIn("SELECT TOP (1) id FROM accounts", translated)
        self.assertTrue(translated.endswith("ORDER BY created_at"))
        self.assertEqual(params, ("c",))

    def test_queries_without_limit_are_untouched(self):
        query = "UPDATE accounts SET balance = balance - ? WHERE id = ?"
        self.assertEqual(adapter.to_tsql(query, (1, "x")), (query, (1, "x")))


class RowTests(unittest.TestCase):
    def test_row_supports_name_index_keys_and_dict(self):
        row = adapter.AzureSQLRow(["id", "name"], (7, "Asha"))
        self.assertEqual(row["id"], 7)
        self.assertEqual(row[1], "Asha")
        self.assertEqual(row.keys(), ["id", "name"])
        self.assertEqual(dict(row), {"id": 7, "name": "Asha"})
        self.assertEqual(list(row), [7, "Asha"])
        with self.assertRaises(IndexError):
            row["missing"]

    def test_cursor_without_results_returns_none_and_empty(self):
        cursor = FakeCursor()
        cursor.description = None
        wrapped = adapter.AzureSQLCursor(cursor)
        self.assertIsNone(wrapped.fetchone())
        self.assertEqual(wrapped.fetchall(), [])


class TokenTests(unittest.TestCase):
    def test_managed_identity_uses_no_secret(self):
        with mock.patch.object(adapter, "ManagedIdentityCredential") as managed, \
                mock.patch.object(adapter, "ClientSecretCredential") as secret:
            adapter.AzureSQLConnection("s", "d", auth="managed_identity")
        managed.assert_called_once_with(client_id=None)
        secret.assert_not_called()

    def test_user_assigned_identity_passes_its_client_id(self):
        with mock.patch.object(adapter, "ManagedIdentityCredential") as managed:
            adapter.AzureSQLConnection(
                "s", "d", auth="managed_identity", managed_identity_client_id="mi-1"
            )
        managed.assert_called_once_with(client_id="mi-1")

    def test_client_secret_mode_is_the_default(self):
        with mock.patch.object(adapter, "ClientSecretCredential") as secret:
            adapter.AzureSQLConnection("s", "d", "cid", "sec", "tid")
        secret.assert_called_once_with("tid", "cid", "sec")

    def test_unknown_auth_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            adapter.AzureSQLConnection("s", "d", auth="password")

    def test_access_token_is_length_prefixed_utf16le(self):
        connection = make_connection()
        connection._credential.get_token.return_value = mock.Mock(token="abc")
        raw = "abc".encode("utf-16-le")
        self.assertEqual(
            connection._connect_attrs(),
            {adapter.SQL_COPT_SS_ACCESS_TOKEN: struct.pack(f"<I{len(raw)}s", len(raw), raw)},
        )
        connection._credential.get_token.assert_called_with(adapter.SQL_SCOPE)

    def test_connection_string_carries_no_secret_or_token(self):
        text = make_connection()._connection_string()
        for forbidden in ("PWD", "UID", "Authentication"):
            self.assertNotIn(forbidden, text)
        self.assertIn("Encrypt=yes", text)
        self.assertIn("TrustServerCertificate=no", text)


class ResilienceTests(unittest.TestCase):
    def test_login_retries_while_serverless_database_resumes(self):
        connection = make_connection()
        connection._connect_attrs = lambda: {}
        resuming = adapter.pyodbc.Error("HY000", "Database is not currently available (40613)")
        good = object()
        with mock.patch.object(
            adapter.pyodbc, "connect", side_effect=[resuming, resuming, good]
        ) as connect, mock.patch.object(adapter.time, "sleep") as sleep:
            self.assertIs(connection._open(), good)
        self.assertEqual(connect.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_login_does_not_retry_other_errors(self):
        connection = make_connection()
        connection._connect_attrs = lambda: {}
        denied = adapter.pyodbc.Error("28000", "Login failed for user (18456)")
        with mock.patch.object(
            adapter.pyodbc, "connect", side_effect=denied
        ) as connect, mock.patch.object(adapter.time, "sleep"):
            with self.assertRaises(adapter.pyodbc.Error):
                connection._open()
        self.assertEqual(connect.call_count, 1)

    def test_lost_connection_is_retried_when_nothing_was_written(self):
        connection = make_connection()
        lost = adapter.pyodbc.Error("08S01", "Communication link failure")
        first = FakeConnection(FakeCursor(fail_with=lost))
        second = FakeConnection(FakeCursor(rows=[(1, "a")]))
        with mock.patch.object(connection, "_open", side_effect=[first, second]):
            row = connection.execute(
                "SELECT id, name FROM customers WHERE id = ?", ("1",)
            ).fetchone()
        self.assertEqual(row["name"], "a")
        self.assertTrue(first.closed)

    def test_lost_connection_is_not_retried_after_a_write_but_next_call_recovers(self):
        connection = make_connection()
        lost = adapter.pyodbc.Error("08S01", "Communication link failure")
        first = FakeConnection(FakeCursor())
        second = FakeConnection(FakeCursor(rows=[(1, "a")]))
        with mock.patch.object(connection, "_open", side_effect=[first, second]):
            connection.execute("UPDATE accounts SET balance = 0 WHERE id = ?", ("a",))
            first._cursor.fail_with = lost
            with self.assertRaises(adapter.pyodbc.Error):
                connection.execute("UPDATE accounts SET balance = 1 WHERE id = ?", ("a",))
            # The dead connection is discarded, so the next tool call works.
            row = connection.execute("SELECT id, name FROM customers").fetchone()
        self.assertEqual(row["name"], "a")

    def test_rollback_on_a_dead_connection_does_not_raise(self):
        connection = make_connection()
        fake = FakeConnection(FakeCursor())
        fake.rollback = mock.Mock(
            side_effect=adapter.pyodbc.Error("08S01", "Communication link failure")
        )
        with mock.patch.object(connection, "_open", return_value=fake):
            connection.execute("DELETE FROM liens WHERE id = ?", ("x",))
            connection.rollback()
        self.assertFalse(connection._dirty)
        self.assertIsNone(connection._conn)

    def test_commit_clears_the_write_flag(self):
        connection = make_connection()
        with mock.patch.object(
            connection, "_open", return_value=FakeConnection(FakeCursor())
        ):
            connection.execute("DELETE FROM liens WHERE id = ?", ("x",))
            self.assertTrue(connection._dirty)
            connection.commit()
            self.assertFalse(connection._dirty)

    def test_other_database_errors_are_not_retried(self):
        connection = make_connection()
        bad = adapter.pyodbc.Error("23000", "Cannot insert NULL")
        fake = FakeConnection(FakeCursor(fail_with=bad))
        with mock.patch.object(connection, "_open", return_value=fake):
            with self.assertRaises(adapter.pyodbc.Error):
                connection.execute("INSERT INTO liens VALUES (?)", ("x",))


if __name__ == "__main__":
    unittest.main()
