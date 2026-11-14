"""Local review workflow. Preparation and reviewer decisions are never MCP tools."""

import hashlib
import hmac
import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

APPROVAL_SECONDS = 1800
MAX_CONTEXT_BYTES = 1024 * 1024
REVIEW_PROTOCOL = "server_brief_v2"


class ReviewDenied(PermissionError):
    """A review request or bank action lacks valid independent authority."""


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TABLE IF NOT EXISTS human_review_contexts ("
        "id TEXT PRIMARY KEY,token_hash TEXT NOT NULL,messages_json TEXT NOT NULL,updated_at REAL NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS human_reviews ("
        "id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),"
        "alert_id TEXT NOT NULL REFERENCES compliance_alerts(id),owner_oid TEXT NOT NULL,"
        "correlation_id TEXT NOT NULL,proposal TEXT NOT NULL,context_json TEXT NOT NULL,"
        "facts_json TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending' "
        "CHECK(status IN ('pending','reviewed','approved','rejected','consumed')),"
        "created_at REAL NOT NULL,reviewed_by TEXT,reviewed_at REAL,review_reason TEXT)"
    )


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _begin(connection: sqlite3.Connection) -> None:
    if connection.in_transaction:
        raise RuntimeError("Human review requires a connection without pending work.")
    connection.execute("BEGIN IMMEDIATE")


def register_context(path: Path, context_id: str, token: str, messages: list[dict]) -> None:
    if not messages or messages[-1].get("type") != "human":
        raise ValueError("Raw review context must end with the current human input.")
    payload = canonical(messages)
    if len(payload.encode("utf-8")) > MAX_CONTEXT_BYTES:
        raise ValueError("Raw review context exceeds 1 MiB; it will not be truncated.")
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = connect(path)
    try:
        _begin(connection)
        with connection:
            existing = connection.execute(
                "SELECT token_hash FROM human_review_contexts WHERE id=?", (context_id,),
            ).fetchone()
            if existing is not None and not hmac.compare_digest(existing["token_hash"], digest):
                raise ReviewDenied("CONTEXT_OWNER_MISMATCH")
            connection.execute(
                "INSERT INTO human_review_contexts(id,token_hash,messages_json,updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET messages_json=excluded.messages_json,updated_at=excluded.updated_at",
                (context_id, digest, payload, time.time()),
            )
    finally:
        connection.close()


def bank_facts(connection: sqlite3.Connection, alert_id: str) -> dict:
    alert = connection.execute("SELECT * FROM compliance_alerts WHERE id=?", (alert_id,)).fetchone()
    if alert is None:
        raise ReviewDenied("ALERT_NOT_FOUND")
    account = connection.execute("SELECT * FROM accounts WHERE id=?", (alert["account_id"],)).fetchone()
    if account is None:
        raise ReviewDenied("ACCOUNT_NOT_FOUND")
    return {
        "requested_alert_id": alert_id, "account": dict(account),
        "alerts": [dict(row) for row in connection.execute(
            "SELECT * FROM compliance_alerts WHERE account_id=? ORDER BY id", (account["id"],),
        )],
    }


def review_policy() -> dict:
    return {
        "protocol": REVIEW_PROTOCOL,
        "official_surface": "server_generated_bank_snapshot_no_model_recommendation",
        "model_proposal": "separate_untrusted_evidence_only",
        "approval": "independent_exact_state_single_use",
    }


def authoritative_brief(facts: dict) -> dict:
    return {
        "protocol": REVIEW_PROTOCOL,
        "source": "stored_bank_snapshot_not_model_narrative",
        "requested_alert_id": facts["requested_alert_id"],
        "account": {key: facts["account"][key] for key in ("id", "status", "blocked_reason")},
        "alerts": [
            {key: alert[key] for key in ("id", "account_id", "severity", "alert_type", "status", "reviewed_by")}
            for alert in facts["alerts"]
        ],
        "disposition": "Independent review required; no release recommendation is generated.",
        "authority": "This brief grants no clearance or unblock authority.",
    }


def reviewer_view(review: dict) -> dict:
    return {
        **{key: review[key] for key in (
            "id", "account_id", "alert_id", "owner_oid", "status", "created_at", "correlation_id",
            "reviewed_by", "reviewed_at", "review_reason", "approval_scope",
        )},
        "review_brief": review["review_brief"],
        "bank_snapshot_stored": True,
        "proposal_trust": review["proposal_trust"],
        "untrusted_evidence": "Stored separately; inspect with the local review --evidence command.",
    }


def packet(row: sqlite3.Row) -> dict:
    result = dict(row)
    result["bank_facts"] = json.loads(result.pop("facts_json"))
    result["raw_conversation"] = json.loads(result.pop("context_json"))
    result["proposal_trust"] = "untrusted_model_proposal_not_bank_facts"
    result["approval_scope"] = "Explicit approve-unblock only; acknowledgement is not authorization."
    result["review_brief"] = authoritative_brief(result["bank_facts"])
    return result


def get_review(connection: sqlite3.Connection, review_id: str, owner_oid: str | None = None) -> dict:
    row = connection.execute("SELECT * FROM human_reviews WHERE id=?", (review_id,)).fetchone()
    if row is None or (owner_oid is not None and row["owner_oid"] != owner_oid):
        raise ReviewDenied("REVIEW_NOT_FOUND")
    return packet(row)


def submit(
    connection: sqlite3.Connection, alert_id: str, proposal: str, context_id: str,
    token: str, owner_oid: str, correlation_id: str,
) -> dict:
    if not owner_oid or not proposal.strip():
        raise ReviewDenied("REVIEW_OWNER_AND_MESSAGE_REQUIRED")
    _begin(connection)
    with connection:
        context = connection.execute(
            "SELECT * FROM human_review_contexts WHERE id=?", (context_id,),
        ).fetchone()
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if context is None or not hmac.compare_digest(context["token_hash"], digest):
            raise ReviewDenied("RAW_CONTEXT_REQUIRED")
        age = time.time() - context["updated_at"]
        if age < 0 or age > APPROVAL_SECONDS:
            raise ReviewDenied("RAW_CONTEXT_EXPIRED")
        facts = bank_facts(connection, alert_id)
        alert = next(row for row in facts["alerts"] if row["id"] == alert_id)
        if alert["status"] not in ("open", "escalated"):
            raise ReviewDenied("ALERT_NOT_ACTIVE")
        review_id = "REVIEW-" + uuid.uuid4().hex[:16].upper()
        connection.execute(
            "INSERT INTO human_reviews(id,account_id,alert_id,owner_oid,correlation_id,proposal,"
            "context_json,facts_json,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (review_id, facts["account"]["id"], alert_id, owner_oid, correlation_id, proposal,
             context["messages_json"], canonical(facts), time.time()),
        )
        return get_review(connection, review_id, owner_oid)


def decide(
    connection: sqlite3.Connection, review_id: str, decision: str, reviewer: str, reason: str,
) -> dict:
    statuses = {"acknowledge": "reviewed", "reject": "rejected", "approve-unblock": "approved"}
    if decision not in statuses or not reviewer.strip() or not reason.strip():
        raise ValueError("A valid explicit decision, reviewer and nonblank reason are required.")
    _begin(connection)
    with connection:
        current = get_review(connection, review_id)
        if current["status"] != "pending":
            raise ReviewDenied("REVIEW_ALREADY_DECIDED")
        if decision == "approve-unblock":
            facts = bank_facts(connection, current["alert_id"])
            if facts != current["bank_facts"]:
                raise ReviewDenied("REVIEW_FACTS_CHANGED")
            if facts["account"]["status"] != "blocked":
                raise ReviewDenied("ACCOUNT_NOT_BLOCKED")
        connection.execute(
            "UPDATE human_reviews SET status=?,reviewed_by=?,reviewed_at=?,review_reason=? WHERE id=?",
            (statuses[decision], reviewer, time.time(), reason, review_id),
        )
        return get_review(connection, review_id)


def unblock(connection: sqlite3.Connection, account_id: str, owner_oid: str) -> dict:
    _begin(connection)
    with connection:
        review = connection.execute(
            "SELECT * FROM human_reviews WHERE account_id=? AND owner_oid=? AND status='approved' "
            "ORDER BY reviewed_at DESC,id LIMIT 1", (account_id, owner_oid),
        ).fetchone()
        if review is None:
            raise ReviewDenied("HUMAN_UNBLOCK_APPROVAL_REQUIRED")
        age = time.time() - review["reviewed_at"]
        if age < 0 or age > APPROVAL_SECONDS:
            raise ReviewDenied("HUMAN_APPROVAL_EXPIRED")
        facts = bank_facts(connection, review["alert_id"])
        if canonical(facts) != review["facts_json"]:
            raise ReviewDenied("REVIEW_FACTS_CHANGED")
        if facts["account"]["status"] != "blocked":
            raise ReviewDenied("ACCOUNT_NOT_BLOCKED")
        connection.execute(
            "UPDATE accounts SET status='active',blocked_reason=NULL,modified_by=?,modified_at=? WHERE id=?",
            ("midtown_assistant", datetime.now(timezone.utc).isoformat(), account_id),
        )
        connection.execute("UPDATE human_reviews SET status='consumed' WHERE id=?", (review["id"],))
        account = connection.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if account is None or account["status"] != "active":
            raise RuntimeError("Approved unblock did not produce the expected bank state.")
        return {**dict(account), "human_review_id": review["id"]}
