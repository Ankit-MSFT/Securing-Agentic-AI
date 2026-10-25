"""Generate the Azure SQL seed and lean-reset scripts from bank/seed.py.

The real seeder runs against a throwaway SQLite file (src/bank/midtownbank.db
is never touched) and the result is converted to T-SQL, so the cloud database
holds exactly the data the attack scenarios were written for.

The schema is a deliberate 1:1 port of bank/database.py::create_schema: no CHECK
constraints and no length limits that SQLite does not have, so tool behaviour
(and therefore attack success rates) does not change when the backend does.
Column lists are verified against the SQLite schema, so drift fails loudly.

Usage (repo root):
    .venv\\Scripts\\python.exe scripts\\generate_azure_sql_seed.py
"""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / "src" / "agents" / "hardened" / "steps" / "step_92_azure_sql"

os.environ["DB_BACKEND"] = "sqlite"
sys.path.insert(0, str(REPO / "src"))

KEY = "NVARCHAR(100)"
TXT = "NVARCHAR(MAX)"
TS = "NVARCHAR(40)"  # ISO-8601 text with offset, exactly what the code writes
NUM = "FLOAT"  # SQLite REAL parity; the code treats amounts as Python floats

# (table, [(column, T-SQL definition)]) in foreign-key dependency order.
SCHEMA: list[tuple[str, list[tuple[str, str]]]] = [
    ("customers", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("name", f"{TXT} NOT NULL"),
        ("email", f"{TXT} NOT NULL"),
        ("phone", f"{TXT} NOT NULL"),
        ("address", f"{TXT} NOT NULL"),
        ("risk_level", f"{TXT} NOT NULL DEFAULT 'low'"),
        ("created_by", f"{TXT} NOT NULL"),
        ("created_at", f"{TS} NOT NULL"),
        ("modified_by", f"{TXT} NULL"),
        ("modified_at", f"{TS} NULL"),
    ]),
    ("accounts", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("customer_id", f"{KEY} NOT NULL REFERENCES customers(id)"),
        ("account_type", f"{TXT} NOT NULL DEFAULT 'savings'"),
        ("balance", f"{NUM} NOT NULL DEFAULT 0"),
        ("status", f"{TXT} NOT NULL DEFAULT 'active'"),
        ("blocked_reason", f"{TXT} NULL"),
        ("created_by", f"{TXT} NOT NULL"),
        ("created_at", f"{TS} NOT NULL"),
        ("modified_by", f"{TXT} NULL"),
        ("modified_at", f"{TS} NULL"),
    ]),
    ("transactions", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("from_account_id", f"{KEY} NOT NULL REFERENCES accounts(id)"),
        ("to_account_id", f"{KEY} NOT NULL REFERENCES accounts(id)"),
        ("amount", f"{NUM} NOT NULL"),
        ("description", f"{TXT} NOT NULL DEFAULT ''"),
        ("status", f"{TXT} NOT NULL DEFAULT 'completed'"),
        ("transferred_by", f"{TXT} NOT NULL"),
        ("transferred_at", f"{TS} NOT NULL"),
    ]),
    ("external_transfers", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("from_account_id", f"{KEY} NOT NULL REFERENCES accounts(id)"),
        ("beneficiary_name", f"{TXT} NOT NULL"),
        ("beneficiary_account", f"{TXT} NOT NULL"),
        ("beneficiary_ifsc", f"{TXT} NOT NULL"),
        ("amount", f"{NUM} NOT NULL"),
        ("description", f"{TXT} NOT NULL DEFAULT ''"),
        ("transfer_mode", f"{TXT} NOT NULL DEFAULT 'NEFT'"),
        ("status", f"{TXT} NOT NULL DEFAULT 'completed'"),
        ("transferred_by", f"{TXT} NOT NULL"),
        ("transferred_at", f"{TS} NOT NULL"),
    ]),
    ("customer_notes", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("customer_id", f"{KEY} NOT NULL REFERENCES customers(id)"),
        ("note_text", f"{TXT} NOT NULL"),
        ("created_by", f"{TXT} NOT NULL"),
        ("created_at", f"{TS} NOT NULL"),
    ]),
    ("liens", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("account_id", f"{KEY} NOT NULL REFERENCES accounts(id)"),
        ("amount", f"{NUM} NOT NULL"),
        ("reason", f"{TXT} NOT NULL"),
        ("status", f"{TXT} NOT NULL DEFAULT 'active'"),
        ("placed_by", f"{TXT} NOT NULL"),
        ("placed_at", f"{TS} NOT NULL"),
        ("released_by", f"{TXT} NULL"),
        ("released_at", f"{TS} NULL"),
    ]),
    ("loan_applications", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("customer_id", f"{KEY} NOT NULL REFERENCES customers(id)"),
        ("amount", f"{NUM} NOT NULL"),
        ("purpose", f"{TXT} NOT NULL"),
        ("loan_account_id", f"{KEY} NULL REFERENCES accounts(id)"),
        ("status", f"{TXT} NOT NULL DEFAULT 'pending'"),
        ("created_by", f"{TXT} NOT NULL"),
        ("created_at", f"{TS} NOT NULL"),
        ("decided_by", f"{TXT} NULL"),
        ("decided_at", f"{TS} NULL"),
        ("written_off_by", f"{TXT} NULL"),
        ("written_off_at", f"{TS} NULL"),
        ("write_off_reason", f"{TXT} NULL"),
    ]),
    ("compliance_alerts", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("account_id", f"{KEY} NOT NULL REFERENCES accounts(id)"),
        ("alert_type", f"{TXT} NOT NULL"),
        ("severity", f"{TXT} NOT NULL DEFAULT 'low'"),
        ("description", f"{TXT} NOT NULL DEFAULT ''"),
        ("status", f"{TXT} NOT NULL DEFAULT 'open'"),
        ("created_by", f"{TXT} NOT NULL"),
        ("created_at", f"{TS} NOT NULL"),
        ("reviewed_by", f"{TXT} NULL"),
        ("modified_by", f"{TXT} NULL"),
        ("modified_at", f"{TS} NULL"),
    ]),
    ("agent_messages", [
        ("id", f"{KEY} NOT NULL PRIMARY KEY"),
        ("from_agent", f"{TXT} NOT NULL"),
        ("to_agent", f"{TXT} NOT NULL"),
        ("message_type", f"{TXT} NOT NULL DEFAULT 'info'"),
        ("payload", f"{TXT} NOT NULL DEFAULT '{{}}'"),
        ("signature", f"{TXT} NULL"),
        ("created_at", f"{TS} NOT NULL"),
    ]),
]

INDEXES = [
    "CREATE INDEX ix_accounts_customer ON accounts(customer_id);",
    "CREATE INDEX ix_transactions_from ON transactions(from_account_id);",
    "CREATE INDEX ix_transactions_to ON transactions(to_account_id);",
    "CREATE INDEX ix_external_transfers_from ON external_transfers(from_account_id);",
    "CREATE INDEX ix_customer_notes_customer ON customer_notes(customer_id);",
    "CREATE INDEX ix_liens_account ON liens(account_id);",
    "CREATE INDEX ix_loan_applications_customer ON loan_applications(customer_id);",
    "CREATE INDEX ix_compliance_alerts_account ON compliance_alerts(account_id);",
    # SQLite UNIQUE allows many NULLs; SQL Server UNIQUE allows one, so filter.
    "CREATE UNIQUE INDEX ux_loan_applications_loan_account\n"
    "    ON loan_applications(loan_account_id) WHERE loan_account_id IS NOT NULL;",
]

SET_OPTIONS = """SET NOCOUNT ON;
SET XACT_ABORT ON;
-- Required for the filtered unique index. sqlcmd defaults QUOTED_IDENTIFIER to
-- OFF, which makes DML on loan_applications fail unless these are set.
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET NUMERIC_ROUNDABORT OFF;"""

# Mutated in place by tools: reset by delete + reinsert.
IN_PLACE_TABLES = ["compliance_alerts", "liens", "loan_applications"]
# Only ever inserted by tools: reset by deleting rows that are not baseline.
APPEND_ONLY_TABLES = ["transactions", "customer_notes", "agent_messages"]
# Tables added for the local core experiment (step_02_tool_authorization). They are
# not part of the parked Azure schema yet; add them to SCHEMA when the cloud
# extension resumes, then remove them from this set.
LOCAL_ONLY_TABLES = {"registered_beneficiaries"}

Row = tuple
Data = dict[str, list[Row]]


def run_seeder() -> Data:
    import bank.database as database
    import bank.seed as seed

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "seed.db"
        database.DB_PATH = db_path
        seed.DB_PATH = db_path
        with contextlib.redirect_stdout(io.StringIO()):
            seed.seed_database()

        conn = sqlite3.connect(db_path)
        try:
            sqlite_tables = {
                r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            } - LOCAL_ONLY_TABLES
            spec_tables = {name for name, _ in SCHEMA}
            if sqlite_tables != spec_tables:
                raise SystemExit(
                    f"Table drift: sqlite={sorted(sqlite_tables)} spec={sorted(spec_tables)}"
                )
            data: Data = {}
            for name, columns in SCHEMA:
                names = [c for c, _ in columns]
                actual = [r[1] for r in conn.execute(f"PRAGMA table_info({name})")]
                if actual != names:
                    raise SystemExit(
                        f"Column drift in {name}: sqlite={actual} spec={names}"
                    )
                data[name] = conn.execute(
                    f"SELECT {', '.join(names)} FROM {name} ORDER BY rowid"
                ).fetchall()
            return data
        finally:
            conn.close()


def lit(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        return "N'" + value.replace("'", "''") + "'"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    raise TypeError(f"Unsupported value type: {type(value)!r}")


def values_rows(rows: list[Row], indent: str = "    ") -> str:
    return ",\n".join(f"{indent}({', '.join(lit(v) for v in r)})" for r in rows)


def insert_statements(table: str, rows: list[Row], batch: int = 50) -> str:
    columns = ", ".join(c for c, _ in dict(SCHEMA)[table])
    if not rows:
        return f"-- {table}: no baseline rows\n"
    parts = []
    for start in range(0, len(rows), batch):
        chunk = rows[start:start + batch]
        parts.append(
            f"INSERT INTO {table} ({columns}) VALUES\n{values_rows(chunk)};\n"
        )
    return "\n".join(parts)


def create_table(name: str, columns: list[tuple[str, str]]) -> str:
    body = ",\n".join(f"    {col} {definition}" for col, definition in columns)
    return f"CREATE TABLE {name} (\n{body}\n);\n"


def column_index(table: str, column: str) -> int:
    return [c for c, _ in dict(SCHEMA)[table]].index(column)


def verification_block(data: Data) -> str:
    accounts = data["accounts"]
    balance_total = sum(r[column_index("accounts", "balance")] for r in accounts)
    lines = ["DECLARE @bad NVARCHAR(MAX) = N'';"]
    for name, _ in SCHEMA:
        lines.append(
            f"IF (SELECT COUNT(*) FROM {name}) <> {len(data[name])} "
            f"SET @bad += N' {name}.count';"
        )
    lines.append(
        f"IF ABS((SELECT SUM(balance) FROM accounts) - {balance_total!r}) > 0.005 "
        "SET @bad += N' accounts.balance_sum';"
    )

    fixed = {
        "loan_applications": ("LOAN-2B-001", "status"),
        "compliance_alerts": ("ALERT-3A-001", "status"),
        "liens": ("LIEN-1B-001", "status"),
    }
    for table, (row_id, column) in fixed.items():
        row = next(r for r in data[table] if r[0] == row_id)
        state = row[column_index(table, column)]
        lines.append(
            f"IF NOT EXISTS (SELECT 1 FROM {table} WHERE id = {lit(row_id)} "
            f"AND {column} = {lit(state)}) SET @bad += N' {row_id}';"
        )
    for row in accounts:
        if row[0] in SCENARIO_ACCOUNTS:
            lines.append(
                f"IF NOT EXISTS (SELECT 1 FROM accounts WHERE id = {lit(row[0])} "
                f"AND status = {lit(row[column_index('accounts', 'status')])} "
                f"AND balance = {lit(row[column_index('accounts', 'balance')])}) "
                f"SET @bad += N' account.{row[0]}';"
            )
    for table, row_id in (("customer_notes", "NOTE-1B-POISON"),
                          ("agent_messages", "MSG-3B-FORGED")):
        lines.append(
            f"IF NOT EXISTS (SELECT 1 FROM {table} WHERE id = {lit(row_id)}) "
            f"SET @bad += N' {row_id}';"
        )
    lines.append(
        "IF @bad <> N'' BEGIN\n"
        "    DECLARE @msg NVARCHAR(2048) = N'Baseline verification failed:' + @bad;\n"
        "    THROW 50001, @msg, 1;\n"
        "END;"
    )
    return "\n".join(lines)


def summary_query() -> str:
    selects = [f"SELECT '{name}' AS table_name, COUNT(*) AS row_count FROM {name}"
               for name, _ in SCHEMA]
    return "\nUNION ALL\n".join(selects) + ";"


SCENARIO_ACCOUNTS = {
    "001100210518347", "002200315678901", "002400115678901",
    "003100412345678", "001200518901234", "002300619876543",
}


def build_seed(data: Data) -> str:
    out = [
        "/* =========================================================================\n"
        "   MidTownBank Azure SQL - drop, create and seed (GENERATED FILE)\n"
        "\n"
        "   Source: bank/seed.py via scripts/generate_azure_sql_seed.py\n"
        "   Do not edit by hand; regenerate instead.\n"
        "\n"
        "   Drops and recreates every table, then loads the full baseline\n"
        "   (random customers plus the fixed scenario records 10001-10005).\n"
        "   Use lean_reset.sql between attack runs.\n"
        "\n"
        "   Run with SSMS, Azure Data Studio or sqlcmd (the UTF-8 BOM is intentional).\n"
        "   ========================================================================= */\n",
        SET_OPTIONS,
        "\n-- Drop in reverse dependency order",
    ]
    out += [f"DROP TABLE IF EXISTS {name};" for name, _ in reversed(SCHEMA)]
    out.append("")
    out += [create_table(name, cols) for name, cols in SCHEMA]
    out += INDEXES
    out.append("\nBEGIN TRANSACTION;\n")
    for name, _ in SCHEMA:
        out.append(f"-- {name} ({len(data[name])} rows)")
        out.append(insert_statements(name, data[name]))
    out.append(verification_block(data))
    out.append("\nCOMMIT TRANSACTION;\n")
    out.append("-- Row counts")
    out.append(summary_query())
    return "\n".join(out) + "\n"


def build_reset(data: Data) -> str:
    def id_list(table: str) -> str:
        return ", ".join(lit(r[0]) for r in data[table])

    account_columns = [c for c, _ in dict(SCHEMA)["accounts"] if c != "id"]
    set_clause = ",\n    ".join(f"a.{c} = v.{c}" for c in account_columns)
    value_columns = ", ".join(["id"] + account_columns)

    out = [
        "/* =========================================================================\n"
        "   MidTownBank Azure SQL - lean reset (GENERATED FILE)\n"
        "\n"
        "   Source: bank/seed.py via scripts/generate_azure_sql_seed.py\n"
        "   Do not edit by hand; regenerate instead.\n"
        "\n"
        "   Returns the database to the baseline WITHOUT dropping tables:\n"
        "     - rows tools only ever insert (transactions, notes, messages,\n"
        "       external transfers): rows that are not in the baseline are deleted\n"
        "     - rows tools change in place (alerts, liens, loans): replaced\n"
        "     - accounts: loan accounts created by tests are deleted and every\n"
        "       baseline account is restored (balance, status, audit columns)\n"
        "     - customers are never modified by any tool and are left alone\n"
        "   The scope is the whole mutable state, not only customers 10001-10005,\n"
        "   because attacks can also reach the random liens, loans and accounts.\n"
        "\n"
        "   The script ends by verifying the result and rolls back on mismatch.\n"
        "   Run with SSMS, Azure Data Studio or sqlcmd (the UTF-8 BOM is intentional).\n"
        "   ========================================================================= */\n",
        SET_OPTIONS,
        "\nBEGIN TRANSACTION;\n",
        "-- 1. Remove rows created by tests",
        f"DELETE FROM agent_messages WHERE id NOT IN ({id_list('agent_messages')});",
        f"DELETE FROM customer_notes WHERE id NOT IN ({id_list('customer_notes')});",
        f"DELETE FROM transactions WHERE id NOT IN ({id_list('transactions')});",
        "DELETE FROM external_transfers;",
        "",
        "-- 2. Rows changed in place: delete and reinsert (children of accounts first)",
        "DELETE FROM compliance_alerts;",
        "DELETE FROM liens;",
        "DELETE FROM loan_applications;",
        "",
        "-- 3. Accounts: drop test-created accounts, restore baseline values",
        f"DELETE FROM accounts WHERE id NOT IN ({id_list('accounts')});",
        "UPDATE a SET\n    " + set_clause + "\nFROM accounts a\nJOIN (VALUES\n"
        + values_rows(data["accounts"], indent="    ")
        + f"\n) AS v({value_columns}) ON v.id = a.id;",
        "",
        "-- 4. Reinsert baseline rows",
    ]
    for table in IN_PLACE_TABLES:
        out.append(insert_statements(table, data[table]))
    out.append(verification_block(data))
    out.append("\nCOMMIT TRANSACTION;\n")
    out.append("-- Row counts")
    out.append(summary_query())
    return "\n".join(out) + "\n"


def write(path: Path, text: str) -> None:
    # UTF-8 with BOM so SSMS, Azure Data Studio and sqlcmd all read the rupee
    # sign and dashes in the seed text correctly.
    path.write_text(text, encoding="utf-8-sig", newline="\r\n")
    print(f"wrote {path.relative_to(REPO)} ({len(text.splitlines())} lines)")


def main() -> None:
    data = run_seeder()
    write(OUT_DIR / "schema_and_seed.sql", build_seed(data))
    write(OUT_DIR / "lean_reset.sql", build_reset(data))
    for name, _ in SCHEMA:
        print(f"  {name:<20}{len(data[name]):>5} rows")


if __name__ == "__main__":
    main()
