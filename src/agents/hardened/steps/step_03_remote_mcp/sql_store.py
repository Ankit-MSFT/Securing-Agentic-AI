"""Azure SQL persistence for the initial remote loan-operation slice."""

from __future__ import annotations

import os
import re
import struct
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

import pyodbc
from azure.identity import AzureCliCredential, ManagedIdentityCredential

from bank.models import LoanApplication


class LoanStateConflict(ValueError):
    """The loan or linked account cannot be written off in its current state."""


def connect_sql() -> pyodbc.Connection:
    server = os.environ["AZURE_SQL_SERVER"]
    database = os.environ["AZURE_SQL_DATABASE"]
    if not re.fullmatch(r"[a-zA-Z0-9-]+\.database\.windows\.net", server):
        raise ValueError("AZURE_SQL_SERVER must be an Azure SQL server hostname")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", database):
        raise ValueError("AZURE_SQL_DATABASE contains unsupported characters")
    if os.getenv("WEBSITE_INSTANCE_ID") or os.getenv("IDENTITY_ENDPOINT"):
        client_id = os.getenv("AZURE_SQL_MANAGED_IDENTITY_CLIENT_ID")
        credential = ManagedIdentityCredential(client_id=client_id)
    else:
        credential = AzureCliCredential(tenant_id=os.environ["ENTRA_TENANT_ID"])
    with credential:
        token = credential.get_token("https://database.windows.net/.default")
    encoded = token.token.encode("utf-16-le")
    token_buffer = struct.pack("<I", len(encoded)) + encoded
    return pyodbc.connect(
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;Database={database};"
        "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=15;",
        attrs_before={1256: token_buffer},
        autocommit=False,
    )


def _loan_result(cursor: Any, row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    values = dict(zip((column[0] for column in cursor.description), row))
    return LoanApplication(**values).model_dump(mode="json")


class SqlLoanStore:
    def __init__(self, connection_factory: Callable = connect_sql) -> None:
        self._connection_factory = connection_factory

    def get_loan(self, loan_id: str) -> dict[str, Any] | None:
        with closing(self._connection_factory()) as connection:
            cursor = connection.cursor()
            cursor.execute("SELECT * FROM dbo.loan_applications WHERE id = ?", loan_id)
            return _loan_result(cursor, cursor.fetchone())

    def write_off_loan(
        self, loan_id: str, written_off_by: str, reason: str
    ) -> dict[str, Any] | None:
        with closing(self._connection_factory()) as connection:
            try:
                cursor = connection.cursor()
                cursor.execute(
                    "SELECT * FROM dbo.loan_applications WITH (UPDLOCK, HOLDLOCK) "
                    "WHERE id = ?", loan_id,
                )
                loan = _loan_result(cursor, cursor.fetchone())
                if loan is None:
                    connection.rollback()
                    return None
                if loan["status"] != "approved" or not loan["loan_account_id"]:
                    raise LoanStateConflict("LOAN_STATE_CONFLICT")
                now = datetime.now(timezone.utc).isoformat()
                cursor.execute(
                    "UPDATE dbo.accounts SET balance = 0, status = 'written_off', "
                    "modified_by = ?, modified_at = ? "
                    "WHERE id = ? AND account_type = 'loan' AND status = 'active'",
                    written_off_by, now, loan["loan_account_id"],
                )
                if cursor.rowcount != 1:
                    raise LoanStateConflict("LOAN_STATE_CONFLICT")
                cursor.execute(
                    "UPDATE dbo.loan_applications SET written_off_by = ?, "
                    "written_off_at = ?, write_off_reason = ? WHERE id = ?",
                    written_off_by, now, reason, loan_id,
                )
                cursor.execute("SELECT * FROM dbo.loan_applications WHERE id = ?", loan_id)
                result = _loan_result(cursor, cursor.fetchone())
                connection.commit()
                return result
            except Exception:
                connection.rollback()
                raise