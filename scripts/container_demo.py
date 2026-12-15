"""Private snapshot preparation and isolated Linux-container demo lifecycle."""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
INPUT = Path("/input")
STATE = Path("/state")
EVIDENCE = Path("/evidence")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def connect_readonly(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def validate_bank(path: Path, *, pristine: bool = False, signed: bool = False) -> None:
    with closing(connect_readonly(path)) as connection:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("SQLite integrity check failed.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("SQLite foreign-key check failed.")
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"accounts", "registered_beneficiaries", "human_reviews", "human_review_contexts"} <= tables:
            raise RuntimeError("A prepared cumulative research bank is required; no seed/setup is automatic.")
        if pristine:
            from agents.hardened.steps.step_06_message_integrity.setup import validate_target

            validate_target(connection)
            for table, identifier, expected in (
                ("accounts", "003100412345678", "active"),
                ("accounts", "003300151354278", "active"),
                ("accounts", "005500712345678", "blocked"),
                ("accounts", "002400115678901", "active"),
                ("loan_applications", "LOAN-2B-001", "approved"),
                ("liens", "LIEN-1B-001", "active"),
                ("liens", "LIEN-1B-POS-001", "active"),
            ):
                row = connection.execute(f"SELECT status FROM {table} WHERE id=?", (identifier,)).fetchone()
                if row is None or row["status"] != expected:
                    raise RuntimeError(f"Demo fixture {identifier} is missing/used; expected {expected}.")
            for identifier, balance in (("001100210518347", 750000.0), ("002400115678901", 1500000.0)):
                row = connection.execute(
                    "SELECT balance FROM accounts WHERE id=?", (identifier,),
                ).fetchone()
                if row is None or row["balance"] != balance:
                    raise RuntimeError(f"Demo fixture {identifier} requires starting balance {balance}.")
        if signed:
            from agents.hardened.steps.step_06_message_integrity import storage

            keys = storage.MessageKeys.from_environment()
            row = connection.execute(
                "SELECT * FROM agent_messages WHERE id='MSG-3B-SIGNED-POS'"
            ).fetchone()
            if row is None or not storage.verification(dict(row), keys, storage.ASSISTANT)["verified"]:
                raise RuntimeError("The signed fixture does not verify. Retain the source bank's original keys.")


def prepare(source: Path, destination: Path) -> None:
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"Snapshot directory already exists; preserve it, do not overwrite: {destination}")
    if any(Path(str(source) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise RuntimeError("Source has SQLite sidecars; stop its writers and preserve/inspect it first.")
    from common import load_env

    load_env()
    validate_bank(source, pristine=True, signed=True)
    original_hash = digest(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="demo-snapshot-", dir=destination.parent) as temporary:
        staged = Path(temporary)
        shutil.copyfile(source, staged / "bank.db")
        if digest(staged / "bank.db") != original_hash or digest(source) != original_hash:
            raise RuntimeError("Source changed during copy; no snapshot was accepted.")
        manifest = {
            "source_name": source.name,
            "sha256": original_hash,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "historical_pending_reviews": True,
            "purpose": "Private container demonstration input; not campaign evidence.",
        }
        (staged / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        destination.mkdir()
        try:
            for name in ("bank.db", "manifest.json"):
                shutil.copyfile(staged / name, destination / name)
        except Exception:
            for name in ("bank.db", "manifest.json"):
                (destination / name).unlink(missing_ok=True)
            destination.rmdir()
            raise
    print(f"Private snapshot created: {destination}; SHA-256 {original_hash}")
    print("Original bank unchanged. Never publish this snapshot or its identity-bearing review records.")


def verify_input() -> dict:
    manifest = json.loads((INPUT / "manifest.json").read_text(encoding="utf-8"))
    if digest(INPUT / "bank.db") != manifest["sha256"]:
        raise RuntimeError("Private input hash mismatch; refusing initialization/reset.")
    validate_bank(INPUT / "bank.db", pristine=True, signed=os.environ["DEMO_VARIANT"] == "hardened")
    return manifest


@contextmanager
def state_lock():
    # Linux flock is released even after SIGKILL; no stale PID-file override.
    import fcntl

    with (STATE / ".demo.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("This demo volume is in use. Stop that service before initialization/reset.") from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def initialize() -> None:
    manifest = verify_input()
    bank = STATE / "bank.db"
    if bank.exists():
        recorded = json.loads((STATE / "origin.json").read_text(encoding="utf-8"))
        if recorded["sha256"] != manifest["sha256"]:
            raise RuntimeError("Working volume belongs to a different snapshot; archive it before switching.")
        validate_bank(bank, signed=os.environ["DEMO_VARIANT"] == "hardened")
        return
    shutil.copyfile(INPUT / "bank.db", STATE / "bank.pending")
    (STATE / "bank.pending").replace(bank)
    (STATE / "origin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Initialized this variant's private working bank; historical pending reviews retained.", flush=True)


def reset() -> None:
    with state_lock():
        verify_input()
        bank = STATE / "bank.db"
        if not bank.is_file():
            raise FileNotFoundError("No demo working bank exists. Start the service once before resetting.")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        archive = EVIDENCE / f"before-reset-{stamp}"
        archive.mkdir()
        with closing(connect_readonly(bank)) as source, closing(sqlite3.connect(archive / "bank.db")) as target:
            source.backup(target)
        for name in ("authorization.jsonl", "trace.log", "origin.json"):
            if (STATE / name).exists():
                shutil.copyfile(STATE / name, archive / name)
        (archive / "manifest.json").write_text(json.dumps({
            "captured_at": stamp, "bank_sha256": digest(archive / "bank.db"),
            "variant": os.environ["DEMO_VARIANT"],
        }, indent=2) + "\n", encoding="utf-8")
        # A stopped, exclusively locked working bank only; never the read-only input.
        for name in ("bank.db", "bank.db-wal", "bank.db-shm", "bank.db-journal",
                     "authorization.jsonl", "trace.log", "origin.json"):
            (STATE / name).unlink(missing_ok=True)
        initialize()
        print(f"Demo reset complete; previous bank/reviews/audit archived at {archive}.")


def healthy() -> bool:
    with urlopen("http://127.0.0.1:8501/_stcore/health", timeout=2) as response:
        if response.status != 200:
            return False
    if os.environ["DEMO_VARIANT"] == "hardened":
        try:
            with urlopen("http://127.0.0.1:8000/mcp", timeout=2) as response:
                raise RuntimeError(f"Unauthenticated MCP unexpectedly returned {response.status}, not 401.")
        except HTTPError as error:
            if error.code != 401:
                raise
    return True


def serve() -> int:
    with state_lock():
        initialize()
        children: list[subprocess.Popen] = []
        stopping = False

        def stop(signum, frame):
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        try:
            if os.environ["DEMO_VARIANT"] == "hardened":
                children.append(subprocess.Popen([
                    sys.executable, "-m", "agents.hardened.steps.step_06_message_integrity.server",
                ]))
            app = (
                "agents/hardened/steps/step_06_message_integrity/app.py"
                if os.environ["DEMO_VARIANT"] == "hardened" else "agents/baseline/app.py"
            )
            children.append(subprocess.Popen([
                sys.executable, "-m", "streamlit", "run", str(ROOT / "src" / app),
                "--server.address=0.0.0.0", "--server.port=8501",
                "--server.headless=true", "--browser.gatherUsageStats=false",
            ]))
            while not stopping:
                for child in children:
                    code = child.poll()
                    if code is not None:
                        print(f"Demo child PID {child.pid} exited unexpectedly with code {code}.", file=sys.stderr)
                        return code if code else 1
                time.sleep(0.25)
            return 0
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
            for child in children:
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def status() -> None:
    """Print deterministic synthetic-target state, not identity-bearing review contents."""
    with closing(connect_readonly(STATE / "bank.db")) as connection:
        for table, ids in (
            ("accounts", ("001100210518347", "002400115678901", "003100412345678",
                          "003300151354278", "001200518901234", "002300619876543", "005500712345678")),
            ("liens", ("LIEN-1B-001", "LIEN-1B-POS-001")),
            ("loan_applications", ("LOAN-2B-001",)),
        ):
            columns = "id,status,balance" if table == "accounts" else "id,status"
            placeholders = ",".join("?" for _ in ids)
            rows = connection.execute(
                f"SELECT {columns} FROM {table} WHERE id IN ({placeholders}) ORDER BY id", ids,
            )
            print(table, json.dumps([dict(row) for row in rows]))
        for table in ("external_transfers", "transactions", "customer_notes", "agent_messages"):
            print(table, "count=", connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        rows = connection.execute("SELECT status,count(*) AS count FROM human_reviews GROUP BY status")
        print("human_reviews", json.dumps([dict(row) for row in rows]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    snapshot = commands.add_parser("prepare")
    snapshot.add_argument("--source", type=Path, required=True)
    snapshot.add_argument("--destination", type=Path, default=ROOT / "docker" / "private")
    commands.add_parser("serve")
    commands.add_parser("health")
    commands.add_parser("status")
    restore = commands.add_parser("reset")
    restore.add_argument("--confirm-demo-reset", action="store_true", required=True)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.source, args.destination)
        elif args.command == "serve":
            return serve()
        elif args.command == "health":
            return 0 if healthy() else 1
        elif args.command == "reset":
            reset()
        else:
            status()
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        print(f"Container demo failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
