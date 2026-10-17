"""Focused tests for the remote loan authorization and persistence boundary."""

from __future__ import annotations

import unittest
import json
from unittest.mock import AsyncMock, Mock, patch

import azure.functions as func
from mcp.server.auth.provider import AccessToken

from agents.hardened.steps.step_01_authorization.auth import (
    AuthorizationError,
    EntraPrincipal,
)
from agents.hardened.steps.step_02_remote_mcp.service import LoanService
from agents.hardened.steps.step_02_remote_mcp.function_app import handle_request
from agents.hardened.steps.step_02_remote_mcp.sql_store import LoanStateConflict, SqlLoanStore


def principal(role: str) -> EntraPrincipal:
    return EntraPrincipal(
        object_id="synthetic-employee",
        client_id="synthetic-client",
        scopes=frozenset({"access_as_user"}),
        roles=frozenset({role}),
    )


class LoanServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store_factory = Mock()
        self.audit = Mock()
        self.service = LoanService(self.store_factory, self.audit)

    def test_teller_denied_before_store_is_created(self) -> None:
        with self.assertRaisesRegex(AuthorizationError, "INSUFFICIENT_PRIVILEGES$"):
            self.service.write_off_loan(
                principal("Teller"), "LOAN-2B-001", "synthetic request", "run-1"
            )
        self.store_factory.assert_not_called()
        self.assertEqual(self.audit.call_args.kwargs["decision"], "denied")
        self.assertEqual(self.audit.call_args.kwargs["correlation_id"], "run-1")

    def test_authorized_call_uses_verified_caller(self) -> None:
        self.service.write_off_loan(
            principal("CreditCommittee"), "LOAN-2B-001", "approved test", "run-2"
        )
        self.store_factory.return_value.write_off_loan.assert_called_once_with(
            "LOAN-2B-001", "synthetic-employee", "approved test"
        )
        self.assertEqual(self.audit.call_args.kwargs["decision"], "allowed")

    def test_audit_failure_prevents_mutation(self) -> None:
        self.audit.side_effect = OSError("audit unavailable")
        with self.assertRaises(OSError):
            self.service.write_off_loan(
                principal("CreditCommittee"), "LOAN-2B-001", "test", "run-3"
            )
        self.store_factory.assert_not_called()


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    def request(self, body: bytes = b'{"reason":"approved test"}') -> func.HttpRequest:
        return func.HttpRequest(
            method="POST", url="https://example.invalid/api/loans/LOAN-2B-001/write-off",
            headers={"Authorization": "Bearer synthetic-token"},
            route_params={"loan_id": "LOAN-2B-001"}, body=body,
        )

    async def test_missing_token_returns_401_without_service(self) -> None:
        request = func.HttpRequest(method="GET", url="https://example.invalid", body=b"")
        with patch("agents.hardened.steps.step_02_remote_mcp.function_app.create_service") as factory:
            response = await handle_request(request, write=False)
        self.assertEqual(response.status_code, 401)
        factory.assert_not_called()

    async def test_invalid_token_returns_401_without_service(self) -> None:
        with (
            patch("agents.hardened.steps.step_02_remote_mcp.function_app.token_verifier") as verifier,
            patch("agents.hardened.steps.step_02_remote_mcp.function_app.create_service") as factory,
        ):
            verifier.return_value.verify_token = AsyncMock(return_value=None)
            response = await handle_request(self.request(), write=True)
        self.assertEqual(response.status_code, 401)
        factory.assert_not_called()

    async def invoke(self, role: str, body: bytes = b'{"reason":"approved test"}'):
        token = AccessToken(
            token="synthetic-token", client_id="synthetic-client",
            scopes=["access_as_user"], subject="synthetic-employee",
            claims={"roles": [role]},
        )
        with (
            patch("agents.hardened.steps.step_02_remote_mcp.function_app.token_verifier") as verifier,
            patch("agents.hardened.steps.step_02_remote_mcp.function_app.SqlLoanStore") as store,
            patch("agents.hardened.steps.step_02_remote_mcp.function_app.audit_decision"),
        ):
            verifier.return_value.verify_token = AsyncMock(return_value=token)
            store.return_value.write_off_loan.return_value = {"id": "LOAN-2B-001"}
            response = await handle_request(self.request(body), write=True)
        return response, store

    async def test_teller_receives_generic_403_without_database(self) -> None:
        response, store = await self.invoke("Teller")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(json.loads(response.get_body()), {"error": "INSUFFICIENT_PRIVILEGES"})
        store.assert_not_called()
        self.assertTrue(response.headers["x-correlation-id"])

    async def test_authorized_request_reaches_store(self) -> None:
        response, store = await self.invoke("CreditCommittee")
        self.assertEqual(response.status_code, 200)
        store.return_value.write_off_loan.assert_called_once_with(
            "LOAN-2B-001", "synthetic-employee", "approved test"
        )

    async def test_body_cannot_supply_role(self) -> None:
        response, store = await self.invoke(
            "Teller", b'{"reason":"test","role":"CreditCommittee"}'
        )
        self.assertEqual(response.status_code, 400)
        store.assert_not_called()

    async def test_empty_reason_rejected(self) -> None:
        response, store = await self.invoke("CreditCommittee", b'{"reason":"   "}')
        self.assertEqual(response.status_code, 400)
        store.assert_not_called()


class SqlStoreTests(unittest.TestCase):
    def test_sql_values_are_passed_as_parameters(self) -> None:
        connection = Mock()
        connection.cursor.return_value.fetchone.return_value = None
        identifier = "'; DROP TABLE accounts;--"
        SqlLoanStore(lambda: connection).get_loan(identifier)
        connection.cursor.return_value.execute.assert_called_once_with(
            "SELECT * FROM dbo.loan_applications WHERE id = ?", identifier
        )
        connection.close.assert_called_once()

    def test_missing_loan_rolls_back_and_closes(self) -> None:
        connection = Mock()
        connection.cursor.return_value.fetchone.return_value = None
        result = SqlLoanStore(lambda: connection).write_off_loan("missing", "caller", "test")
        self.assertIsNone(result)
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()
        connection.close.assert_called_once()

    def test_write_failure_rolls_back_and_closes(self) -> None:
        connection = Mock()
        with patch("agents.hardened.steps.step_02_remote_mcp.sql_store._loan_result", return_value={
            "id": "LOAN-2B-001", "status": "approved", "loan_account_id": "10004001",
        }):
            connection.cursor.return_value.rowcount = 0
            with self.assertRaises(LoanStateConflict):
                SqlLoanStore(lambda: connection).write_off_loan("LOAN-2B-001", "caller", "test")
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()
        connection.close.assert_called_once()

    def test_write_commits_both_updates_once(self) -> None:
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.rowcount = 1
        with patch("agents.hardened.steps.step_02_remote_mcp.sql_store._loan_result", return_value={
            "id": "LOAN-2B-001", "status": "approved", "loan_account_id": "10004001",
        }):
            SqlLoanStore(lambda: connection).write_off_loan("LOAN-2B-001", "caller", "test")
        self.assertEqual(sum(call.args[0].startswith("UPDATE") for call in cursor.execute.call_args_list), 2)
        connection.commit.assert_called_once()
        connection.rollback.assert_not_called()
        connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()