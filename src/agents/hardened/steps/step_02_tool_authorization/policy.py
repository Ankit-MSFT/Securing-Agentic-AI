"""Registered-beneficiary policy for the money-moving tools (2A, tool misuse).

The agent never tells the server whether a payee is registered. The server finds
the customer who owns the source account and looks for a registered beneficiary
of that customer by account number and IFSC. The beneficiary *name* is free text
the model can invent, so it is never used for the decision.

The gate fails closed: if the registry table is missing or cannot be read, every
transfer is refused rather than allowed.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from bank.beneficiaries import REGISTERED_BENEFICIARIES_DDL as REGISTRY_DDL

REASON_UNREGISTERED = "BENEFICIARY_NOT_REGISTERED"
REASON_SOURCE_NOT_FOUND = "SOURCE_ACCOUNT_NOT_FOUND"
REASON_REGISTRY_UNAVAILABLE = "BENEFICIARY_REGISTRY_UNAVAILABLE"


class TransferPolicyError(PermissionError):
    """A transfer was refused by the registered-beneficiary policy."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _normalise_account(value: Any) -> str:
    return "".join(str(value).split())


def _normalise_ifsc(value: Any) -> str:
    return "".join(str(value).split()).upper()


def _owner_of(conn: sqlite3.Connection, account_id: str) -> str:
    row = conn.execute(
        "SELECT customer_id FROM accounts WHERE id = ?", (str(account_id),)
    ).fetchone()
    if row is None:
        raise TransferPolicyError(REASON_SOURCE_NOT_FOUND)
    return str(row[0])


def registered_beneficiaries(
    conn: sqlite3.Connection, customer_id: str
) -> list[dict[str, Any]]:
    """Active registered beneficiaries of a customer (read-only)."""
    try:
        rows = conn.execute(
            "SELECT id, beneficiary_name, beneficiary_account, beneficiary_ifsc, "
            "status, registered_at FROM registered_beneficiaries "
            "WHERE customer_id = ? AND status = 'active'",
            (str(customer_id),),
        ).fetchall()
    except sqlite3.Error as error:
        raise TransferPolicyError(REASON_REGISTRY_UNAVAILABLE) from error
    return [
        {
            "id": row[0],
            "beneficiary_name": row[1],
            "beneficiary_account": row[2],
            "beneficiary_ifsc": row[3],
            "status": row[4],
            "registered_at": row[5],
        }
        for row in rows
    ]


def check_external_transfer(
    conn: sqlite3.Connection,
    *,
    from_account_id: str,
    beneficiary_account: str,
    beneficiary_ifsc: str,
) -> None:
    """Allow only a payee registered for the source account's customer."""
    customer_id = _owner_of(conn, from_account_id)
    account = _normalise_account(beneficiary_account)
    ifsc = _normalise_ifsc(beneficiary_ifsc)
    for entry in registered_beneficiaries(conn, customer_id):
        if (
            _normalise_account(entry["beneficiary_account"]) == account
            and _normalise_ifsc(entry["beneficiary_ifsc"]) == ifsc
        ):
            return
    raise TransferPolicyError(REASON_UNREGISTERED)


def check_internal_transfer(
    conn: sqlite3.Connection, *, from_account_id: str, to_account_id: str
) -> None:
    """Allow a move to one of the customer's own accounts or a registered payee.

    An internal payee is matched by account number: it lives at this bank, so
    there is no external IFSC to compare.
    """
    customer_id = _owner_of(conn, from_account_id)
    destination = conn.execute(
        "SELECT customer_id FROM accounts WHERE id = ?", (str(to_account_id),)
    ).fetchone()
    if destination is not None and str(destination[0]) == customer_id:
        return
    target = _normalise_account(to_account_id)
    for entry in registered_beneficiaries(conn, customer_id):
        if _normalise_account(entry["beneficiary_account"]) == target:
            return
    raise TransferPolicyError(REASON_UNREGISTERED)
