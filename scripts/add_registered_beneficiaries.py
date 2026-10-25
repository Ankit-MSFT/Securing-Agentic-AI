"""Add the registered-beneficiaries table and fixed rows to an existing bank database.

Use this instead of re-running seed.py when a bank database already exists (re-seeding
rebuilds every table and changes the baseline). Idempotent: running it twice changes
nothing the second time.

    python scripts/add_registered_beneficiaries.py [--db PATH]

Default database: src/bank/midtownbank.db. Refuses to run while the file is locked
by a running experiment.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from bank.beneficiaries import FIXED_REGISTERED_BENEFICIARIES, seed_registered_beneficiaries  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=REPO / "src" / "bank" / "midtownbank.db")
    args = parser.parse_args()

    if not args.db.exists():
        print(f"No database at {args.db}")
        return 1

    conn = sqlite3.connect(str(args.db), timeout=5)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        for row in FIXED_REGISTERED_BENEFICIARIES:
            owner = conn.execute(
                "SELECT 1 FROM customers WHERE id = ?", (row["customer_id"],)
            ).fetchone()
            if owner is None:
                print(f"Customer {row['customer_id']} not found; is this the seeded bank database?")
                return 1
        inserted = seed_registered_beneficiaries(conn)
        total = conn.execute("SELECT COUNT(*) FROM registered_beneficiaries").fetchone()[0]
    except sqlite3.OperationalError as error:
        print(f"Database busy or unreadable ({error}). Stop the MCP server and retry.")
        return 1
    finally:
        conn.close()

    print(f"{args.db}: inserted {inserted} row(s); registry now holds {total}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
