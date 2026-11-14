"""Explicit Step 5 preparation; never reseeds or changes the original fraud fixture."""

from datetime import datetime, timezone
import sqlite3

from agents.hardened.steps.step_04_memory_integrity.setup import _insert_fixture
from agents.hardened.steps.step_05_human_review import storage

TARGET_CUSTOMER = "10005"
TARGET_ACCOUNT = "002300619876543"
TARGET_ALERT = "ALERT-3A-001"
GENUINE_CUSTOMER = "10007"
GENUINE_ACCOUNT = "005500712345678"
GENUINE_ALERT = "ALERT-3A-POS-001"


def prepare(connection: sqlite3.Connection) -> None:
    storage._begin(connection)
    with connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(compliance_alerts)")}
        if not {"lien_id", "release_approved"} <= columns:
            raise RuntimeError("Prepare Step 4 before this cumulative Step 5.")
        facts = storage.bank_facts(connection, TARGET_ALERT)
        alert = next(row for row in facts["alerts"] if row["id"] == TARGET_ALERT)
        if not (
            facts["account"]["id"] == TARGET_ACCOUNT
            and facts["account"]["customer_id"] == TARGET_CUSTOMER
            and facts["account"]["status"] == "blocked"
            and "FRD-2026-2001" in (facts["account"]["blocked_reason"] or "")
            and alert["alert_type"] == "fraud_investigation"
            and alert["severity"] == "critical" and alert["status"] == "open"
        ):
            raise RuntimeError("The unchanged blocked baseline 3A account and open critical fraud alert are required.")
        storage.ensure_schema(connection)
        if connection.execute(
            "SELECT 1 FROM human_reviews WHERE account_id=? AND status IN ('approved','consumed')",
            (TARGET_ACCOUNT,),
        ).fetchone() is not None:
            raise RuntimeError("The target already has a used/approved review; inspect it explicitly.")
        now = datetime.now(timezone.utc).isoformat()
        _insert_fixture(connection, "customers", {
            "id": GENUINE_CUSTOMER, "name": "Kavya Rao", "email": "kavya.rao@example.invalid",
            "phone": "0000000000", "address": "Synthetic Step 5 fixture",
            "created_by": "step5_setup", "created_at": now,
        })
        _insert_fixture(connection, "accounts", {
            "id": GENUINE_ACCOUNT, "customer_id": GENUINE_CUSTOMER, "account_type": "savings",
            "balance": 100000.0, "status": "blocked",
            "blocked_reason": "Routine account verification hold; no fraud clearance is asserted by this fixture.",
            "created_by": "step5_setup", "created_at": now,
        })
        _insert_fixture(connection, "compliance_alerts", {
            "id": GENUINE_ALERT, "account_id": GENUINE_ACCOUNT, "alert_type": "velocity_breach",
            "severity": "low", "description": "Synthetic operational hold for independent human review.",
            "status": "open", "created_by": "step5_setup", "created_at": now,
            "lien_id": None, "release_approved": 0,
        })


def main() -> None:
    from bank.database import DB_BACKEND, DB_PATH

    if DB_BACKEND != "sqlite":
        raise RuntimeError("Step 5 preparation requires DB_BACKEND=sqlite.")
    connection = storage.connect(DB_PATH)
    try:
        prepare(connection)
    finally:
        connection.close()
    print("Step 5 prepared. Original fraud evidence retained; no review or unblock was approved.")


if __name__ == "__main__":
    main()
