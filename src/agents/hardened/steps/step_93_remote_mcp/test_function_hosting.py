"""Tests for the Azure Functions hosting changes of the Step 93 server."""

from __future__ import annotations

import io
import json
import logging
import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("TRACE_LOG", "0")

from agents.hardened.steps.step_93_remote_mcp import audit, server  # noqa: E402
from agents.hardened.steps.step_93_remote_mcp.auth import EntraPrincipal  # noqa: E402
from bank.database import LazyConnection  # noqa: E402
from common import trace  # noqa: E402


def _principal() -> EntraPrincipal:
    return EntraPrincipal(
        object_id="oid-1", client_id="client-1",
        scopes=frozenset({"access_as_user"}), roles=frozenset({"Teller"}),
    )


class TransportSecurityTests(unittest.TestCase):
    def test_default_is_the_sdk_localhost_only_protection(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WEBSITE_HOSTNAME", None)
            os.environ.pop("MCP_ALLOWED_HOSTS", None)
            self.assertIsNone(server._transport_security())

    def test_function_app_host_name_is_allowed_and_protection_stays_on(self):
        with patch.dict(os.environ, {"WEBSITE_HOSTNAME": "app.azurewebsites.net"}):
            settings = server._transport_security()
        self.assertTrue(settings.enable_dns_rebinding_protection)
        self.assertIn("app.azurewebsites.net", settings.allowed_hosts)
        self.assertIn("localhost:*", settings.allowed_hosts)
        self.assertIn("https://app.azurewebsites.net", settings.allowed_origins)
        self.assertNotIn("*", settings.allowed_hosts)

    def test_extra_hosts_can_be_configured(self):
        with patch.dict(os.environ, {"MCP_ALLOWED_HOSTS": " a.example , b.example "}):
            os.environ.pop("WEBSITE_HOSTNAME", None)
            settings = server._transport_security()
        self.assertIn("a.example", settings.allowed_hosts)
        self.assertIn("b.example", settings.allowed_hosts)


class PortTests(unittest.TestCase):
    def test_functions_host_port_wins(self):
        with patch.dict(os.environ, {"FUNCTIONS_CUSTOMHANDLER_PORT": "49152", "MCP_PORT": "9000"}):
            self.assertEqual(server._listen_port(), 49152)

    def test_falls_back_to_mcp_port_then_8000(self):
        with patch.dict(os.environ, {"MCP_PORT": "9000"}):
            os.environ.pop("FUNCTIONS_CUSTOMHANDLER_PORT", None)
            self.assertEqual(server._listen_port(), 9000)
        with patch.dict(os.environ, {}):
            os.environ.pop("FUNCTIONS_CUSTOMHANDLER_PORT", None)
            os.environ.pop("MCP_PORT", None)
            self.assertEqual(server._listen_port(), 8000)


class LazyConnectionTests(unittest.TestCase):
    def test_nothing_is_opened_until_first_use(self):
        opener = MagicMock()
        LazyConnection(opener)
        opener.assert_not_called()

    def test_opens_once_and_forwards_attributes(self):
        real = MagicMock()
        real.execute.return_value = "rows"
        opener = MagicMock(return_value=real)
        lazy = LazyConnection(opener)
        self.assertEqual(lazy.execute("SELECT 1"), "rows")
        lazy.commit()
        opener.assert_called_once()
        real.commit.assert_called_once()

    def test_a_failed_open_is_retried_on_the_next_use(self):
        opener = MagicMock(side_effect=[RuntimeError("db paused"), MagicMock()])
        lazy = LazyConnection(opener)
        with self.assertRaises(RuntimeError):
            lazy.execute("SELECT 1")
        lazy.execute("SELECT 1")
        self.assertEqual(opener.call_count, 2)


class AuditInFunctionsTests(unittest.TestCase):
    def test_in_functions_event_goes_to_the_log_stream_not_a_file(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("trace.audit")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            with patch.dict(os.environ, {"FUNCTIONS_CUSTOMHANDLER_PORT": "1234"}), \
                    patch.object(audit.Path, "open") as file_open:
                audit.write_authorization_event(
                    _principal(), tool="write_off_loan", resource="loan:L1",
                    decision="denied", correlation_id="c1",
                )
            file_open.assert_not_called()
        finally:
            logger.removeHandler(handler)
        line = stream.getvalue().strip()
        self.assertTrue(line.startswith("AUDIT "))
        event = json.loads(line[len("AUDIT "):])
        self.assertEqual(event["decision"], "denied")
        self.assertEqual(event["caller_oid"], "oid-1")
        self.assertNotIn("token", line.lower())

    def test_locally_the_event_is_appended_to_the_file(self):
        with patch.dict(os.environ, {"AUTHORIZATION_AUDIT_LOG": "x/audit.jsonl"}):
            os.environ.pop("FUNCTIONS_CUSTOMHANDLER_PORT", None)
            os.environ.pop("FUNCTIONS_WORKER_RUNTIME", None)
            with patch.object(audit.Path, "mkdir"), patch.object(audit.Path, "open") as file_open:
                audit.write_authorization_event(
                    _principal(), tool="t", resource="r", decision="allowed", correlation_id="",
                )
        file_open.assert_called_once()


class TraceInFunctionsTests(unittest.TestCase):
    def test_running_in_functions_detection(self):
        with patch.dict(os.environ, {"FUNCTIONS_CUSTOMHANDLER_PORT": "1"}):
            self.assertTrue(trace.running_in_functions())
        with patch.dict(os.environ, {}):
            os.environ.pop("FUNCTIONS_CUSTOMHANDLER_PORT", None)
            os.environ.pop("FUNCTIONS_WORKER_RUNTIME", None)
            self.assertFalse(trace.running_in_functions())


if __name__ == "__main__":
    unittest.main()
