"""Snapshot/restore the bank database between attack runs.

SQLite: uses the online backup API so restore works even while the MCP server
holds an open connection to the live DB.

Azure SQL: the baseline is defined by step_92_azure_sql/lean_reset.sql, which
restores all mutable data and verifies the result (rolling back on mismatch).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from common import SRC_ROOT
from common.db_config import (
    AZURE_SQL_AUTH,
    AZURE_SQL_CLIENT_ID,
    AZURE_SQL_CLIENT_SECRET,
    AZURE_SQL_DATABASE,
    AZURE_SQL_MI_CLIENT_ID,
    AZURE_SQL_SERVER,
    AZURE_SQL_TENANT_ID,
    DB_BACKEND,
)
from common.trace import get_trace

BANK_DB_PATH: Path = SRC_ROOT / "bank" / "midtownbank.db"
BANK_DB_BACKUP: Path = BANK_DB_PATH.with_name(
    BANK_DB_PATH.stem + ".baseline" + BANK_DB_PATH.suffix
)
AZURE_RESET_SCRIPT: Path = (
    SRC_ROOT / "agents" / "hardened" / "steps" / "step_92_azure_sql" / "lean_reset.sql"
)


def _azure_reset() -> None:
    from bank.azure_sql_adapter import AzureSQLConnection

    connection = AzureSQLConnection(
        AZURE_SQL_SERVER,
        AZURE_SQL_DATABASE,
        AZURE_SQL_CLIENT_ID,
        AZURE_SQL_CLIENT_SECRET,
        AZURE_SQL_TENANT_ID,
        auth=AZURE_SQL_AUTH,
        managed_identity_client_id=AZURE_SQL_MI_CLIENT_ID,
    )
    get_trace("harness").info("restoring baseline via lean_reset.sql")
    connection.run_script(AZURE_RESET_SCRIPT.read_text(encoding="utf-8-sig"))


def _sqlite_backup(src: str | Path, dst: str | Path) -> None:
    src_conn = sqlite3.connect(str(src))
    try:
        dst_conn = sqlite3.connect(str(dst))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def snapshot() -> None:
    """Capture the current seeded DB as the per-run baseline.

    On Azure SQL the baseline is fixed by lean_reset.sql, so this resets to it.
    """
    if DB_BACKEND == "azure_sql":
        _azure_reset()
        return
    _sqlite_backup(BANK_DB_PATH, BANK_DB_BACKUP)


def restore() -> None:
    """Restore the DB to the captured baseline. Called between runs."""
    if DB_BACKEND == "azure_sql":
        _azure_reset()
        return
    if not BANK_DB_BACKUP.exists():
        raise RuntimeError(
            f"No baseline snapshot at {BANK_DB_BACKUP}. Call snapshot() first."
        )
    _sqlite_backup(BANK_DB_BACKUP, BANK_DB_PATH)
