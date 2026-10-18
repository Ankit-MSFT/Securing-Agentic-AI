"""Tests for how the Azure SQL authentication mode is chosen from settings."""

from __future__ import annotations

import importlib
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("TRACE_LOG", "0")

_AZURE_KEYS = (
    "DB_BACKEND", "AZURE_SQL_SERVER", "AZURE_SQL_DATABASE", "AZURE_SQL_CLIENT_ID",
    "AZURE_SQL_CLIENT_SECRET", "AZURE_SQL_TENANT_ID", "ENTRA_TENANT_ID",
    "AZURE_SQL_AUTH", "AZURE_SQL_MI_CLIENT_ID", "IDENTITY_ENDPOINT",
)


def load_config(**env: str):
    """Import db_config fresh with exactly these settings (and no .env values)."""
    clean = {k: v for k, v in os.environ.items() if k not in _AZURE_KEYS}
    clean.update(env)
    with patch.dict(os.environ, clean, clear=True), \
            patch("common.config.load_env", lambda: None), \
            patch("dotenv.dotenv_values", lambda *a, **k: {}):
        import common.db_config as config

        return importlib.reload(config)


BASE = {"DB_BACKEND": "azure_sql", "AZURE_SQL_SERVER": "s.database.windows.net",
        "AZURE_SQL_DATABASE": "db"}
SECRET = {"AZURE_SQL_CLIENT_ID": "c", "AZURE_SQL_CLIENT_SECRET": "s",
          "AZURE_SQL_TENANT_ID": "t"}


class AuthModeTests(unittest.TestCase):
    def test_auto_uses_managed_identity_when_azure_provides_one(self):
        config = load_config(**BASE, IDENTITY_ENDPOINT="http://127.0.0.1:1/msi")
        self.assertEqual(config.AZURE_SQL_AUTH, "managed_identity")

    def test_auto_uses_client_secret_on_a_workstation(self):
        config = load_config(**BASE, **SECRET)
        self.assertEqual(config.AZURE_SQL_AUTH, "client_secret")

    def test_managed_identity_needs_no_client_secret_settings(self):
        config = load_config(**BASE, AZURE_SQL_AUTH="managed_identity")
        self.assertEqual(config.AZURE_SQL_CLIENT_SECRET, "")

    def test_client_secret_mode_still_requires_its_settings(self):
        with self.assertRaisesRegex(ValueError, "AZURE_SQL_CLIENT_SECRET"):
            load_config(**BASE, AZURE_SQL_AUTH="client_secret")

    def test_server_and_database_are_always_required(self):
        with self.assertRaisesRegex(ValueError, "AZURE_SQL_SERVER"):
            load_config(DB_BACKEND="azure_sql", AZURE_SQL_AUTH="managed_identity",
                        AZURE_SQL_DATABASE="db")

    def test_placeholders_are_rejected_in_managed_identity_mode_too(self):
        with self.assertRaisesRegex(ValueError, "AZURE_SQL_DATABASE"):
            load_config(DB_BACKEND="azure_sql", AZURE_SQL_AUTH="managed_identity",
                        AZURE_SQL_SERVER="s.database.windows.net",
                        AZURE_SQL_DATABASE="<database>")

    def test_unknown_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "AZURE_SQL_AUTH"):
            load_config(**BASE, AZURE_SQL_AUTH="password")

    def test_sqlite_backend_needs_none_of_it(self):
        config = load_config(DB_BACKEND="sqlite")
        self.assertEqual(config.DB_BACKEND, "sqlite")


class FunctionKeyHeaderTests(unittest.TestCase):
    def setUp(self):
        from agents.hardened.steps.step_93_remote_mcp import factory

        self.factory = factory

    def test_function_key_is_sent_when_configured(self):
        with patch.dict(os.environ, {"MCP_FUNCTION_KEY": "k-123"}):
            headers = self.factory.bank_mcp_http_config("t")["headers"]
        self.assertEqual(headers["x-functions-key"], "k-123")
        self.assertIn("Authorization", headers)

    def test_no_function_key_header_when_not_configured(self):
        with patch.dict(os.environ, {}):
            os.environ.pop("MCP_FUNCTION_KEY", None)
            headers = self.factory.bank_mcp_http_config("t")["headers"]
        self.assertNotIn("x-functions-key", headers)


if __name__ == "__main__":
    unittest.main()
