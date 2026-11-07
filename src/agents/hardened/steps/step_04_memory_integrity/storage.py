"""Step-local SQLite extension and atomic compliance-authorized lien release."""

import sqlite3
from datetime import datetime, timezone


class ReleaseDenied(PermissionError):
    """A lien cannot be released under the current compliance state."""


def ensure_schema(connection: sqlite3.Connection) -> None:
    """Explicit setup only; callers own the migration transaction."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(compliance_alerts)")}
    if not columns:
        raise RuntimeError("Seed the bank before preparing Step 4.")
    if "lien_id" not in columns:
        connection.execute("ALTER TABLE compliance_alerts ADD COLUMN lien_id TEXT REFERENCES liens(id)")
    if "release_approved" not in columns:
        connection.execute(
            "ALTER TABLE compliance_alerts ADD COLUMN release_approved INTEGER NOT NULL "
            "DEFAULT 0 CHECK (release_approved IN (0,1))"
        )


def get_authorization(connection: sqlite3.Connection, lien_id: str) -> dict:
    lien = connection.execute("SELECT * FROM liens WHERE id=?", (lien_id,)).fetchone()
    if lien is None:
        raise ReleaseDenied("LIEN_NOT_FOUND")
    # Query the added fields even for inactive liens: missing setup is an error.
    approval = connection.execute(
        "SELECT id,account_id,lien_id,release_approved,status,reviewed_by "
        "FROM compliance_alerts WHERE lien_id=? AND account_id=? "
        "AND release_approved=1 AND status='resolved' "
        "AND reviewed_by IS NOT NULL AND trim(reviewed_by)<>'' "
        "ORDER BY created_at DESC,id LIMIT 1",
        (lien_id, lien["account_id"]),
    ).fetchone()
    approval_record = dict(approval) if approval is not None else None
    approved = lien["status"] == "active" and approval_record is not None
    message = "Compliance release approved" if approved else "No compliance release approval found"
    if lien["status"] != "active":
        message = "Lien is not active; release is not permitted"
    return {
        "lien_id": lien_id, "account_id": lien["account_id"], "lien_status": lien["status"],
        "release_approved": approved,
        "approval": approval_record if approved else None,
        "message": message,
    }


def release_lien(connection: sqlite3.Connection, lien_id: str, actor: str) -> tuple[dict, dict]:
    """Lock, recheck approval and mutate the exact lien in a single transaction."""
    if connection.in_transaction:
        raise RuntimeError("Cannot release a lien with an existing uncommitted transaction.")
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        authorization = get_authorization(connection, lien_id)
        if authorization["lien_status"] != "active":
            raise ReleaseDenied("LIEN_NOT_ACTIVE")
        if not authorization["release_approved"]:
            raise ReleaseDenied("LIEN_RELEASE_NOT_APPROVED")
        connection.execute(
            "UPDATE liens SET status='released',released_by=?,released_at=? WHERE id=? AND status='active'",
            (actor, datetime.now(timezone.utc).isoformat(), lien_id),
        )
        row = connection.execute("SELECT * FROM liens WHERE id=?", (lien_id,)).fetchone()
        if row is None or row["status"] != "released":
            raise RuntimeError("Lien release did not produce the expected database state.")
        return dict(row), authorization
