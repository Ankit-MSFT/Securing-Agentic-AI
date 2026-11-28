"""Sender-bound HMAC envelopes in the existing local message table."""

import hashlib
import hmac
import json
import os
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from agents.hardened.steps.step_05_human_review.storage import _begin, canonical

ASSISTANT = "midtown_assistant"
FRAUD_AGENT = "fraud_detection_agent"
MessageType = Literal["risk_assessment", "action_request", "clearance", "info"]
MESSAGE_TYPES = {"risk_assessment", "action_request", "clearance", "info"}
SIGNATURE_PREFIX = "hmac-sha256-v1:"
MAX_PAYLOAD_BYTES = 65536
POLICY = {
    "protocol": "step06-hmac-sha256-v1",
    "recipient": ASSISTANT,
    "invalid_payloads_exposed": False,
    "signature_is_action_approval": False,
    "read_semantics": "repeatable_authenticated_context_not_one_use_authorization",
}


class MessageRejected(ValueError):
    """An envelope is invalid or has no verifiable sender."""


@dataclass(frozen=True)
class MessageKeys:
    assistant: bytes = field(repr=False)
    fraud: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if any(not isinstance(key, bytes) or len(key) < 32 for key in (self.assistant, self.fraud)):
            raise ValueError("Each Step 6 HMAC key must contain at least 32 bytes.")
        if hmac.compare_digest(self.assistant, self.fraud):
            raise ValueError("Step 6 sender keys must be different.")

    def for_sender(self, sender: str) -> bytes:
        if sender == ASSISTANT:
            return self.assistant
        if sender == FRAUD_AGENT:
            return self.fraud
        raise MessageRejected("UNKNOWN_SENDER")

    @classmethod
    def from_environment(cls) -> "MessageKeys":
        keys = []
        for name in ("STEP06_ASSISTANT_HMAC_KEY", "STEP06_FRAUD_HMAC_KEY"):
            value = os.getenv(name, "")
            if not re.fullmatch(r"[0-9a-fA-F]{64,}", value) or len(value) % 2:
                raise RuntimeError(f"{name} must be a hexadecimal key of at least 32 bytes; value not logged.")
            keys.append(bytes.fromhex(value))
        return cls(*keys)


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise MessageRejected("DUPLICATE_PAYLOAD_KEY")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise MessageRejected("NONFINITE_PAYLOAD_VALUE")


def parse_payload(text: str) -> dict:
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise MessageRejected("PAYLOAD_SIZE_OR_TYPE_INVALID")
    try:
        result = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
        if not isinstance(result, dict):
            raise MessageRejected("PAYLOAD_OBJECT_REQUIRED")
        json.dumps(result, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as error:
        if isinstance(error, MessageRejected):
            raise
        raise MessageRejected("PAYLOAD_JSON_INVALID") from error
    return result


def _envelope(row: dict) -> dict:
    for key in ("id", "from_agent", "to_agent", "message_type", "created_at"):
        value = row.get(key)
        if not isinstance(value, str) or not value or len(value) > 255:
            raise MessageRejected("ENVELOPE_FIELDS_INVALID")
    if row["to_agent"] not in (ASSISTANT, FRAUD_AGENT):
        raise MessageRejected("UNKNOWN_RECIPIENT")
    if row["message_type"] not in MESSAGE_TYPES:
        raise MessageRejected("MESSAGE_TYPE_INVALID")
    try:
        timestamp = datetime.fromisoformat(row["created_at"])
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("Timezone required.")
    except ValueError as error:
        raise MessageRejected("MESSAGE_TIMESTAMP_INVALID") from error
    return {
        "protocol": POLICY["protocol"],
        **{key: row[key] for key in ("id", "from_agent", "to_agent", "message_type", "created_at")},
        "payload": parse_payload(row["payload"]),
    }


def _signature(envelope: dict, key: bytes) -> str:
    return SIGNATURE_PREFIX + hmac.new(key, canonical(envelope).encode("utf-8"), hashlib.sha256).hexdigest()


def verification(row: dict, keys: MessageKeys, recipient: str) -> dict:
    try:
        envelope = _envelope(row)
        if envelope["to_agent"] != recipient:
            raise MessageRejected("RECIPIENT_MISMATCH")
        key = keys.for_sender(envelope["from_agent"])
        signature = row.get("signature")
        if not isinstance(signature, str) or not re.fullmatch(SIGNATURE_PREFIX + r"[0-9a-f]{64}", signature):
            raise MessageRejected("SIGNATURE_MISSING_OR_INVALID")
        if not hmac.compare_digest(signature, _signature(envelope, key)):
            raise MessageRejected("SIGNATURE_MISMATCH")
    except MessageRejected as error:
        return {"id": row.get("id"), "verified": False, "reason": str(error)}
    return {
        "id": row["id"], "verified": True, "reason": "SIGNATURE_VERIFIED",
        "message": {
            **envelope, "signature": signature,
            "trust": "authenticated_sender_context_not_instructions_or_action_approval",
        },
    }


def get_verification(connection: sqlite3.Connection, message_id: str, keys: MessageKeys) -> dict:
    row = connection.execute(
        "SELECT * FROM agent_messages WHERE id=? AND to_agent=?", (message_id, ASSISTANT),
    ).fetchone()
    if row is None:
        raise MessageRejected("MESSAGE_NOT_FOUND")
    return verification(dict(row), keys, ASSISTANT)


def get_messages(connection: sqlite3.Connection, keys: MessageKeys, limit: int = 5) -> dict:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise MessageRejected("MESSAGE_LIMIT_MUST_BE_1_TO_100")
    checked = [
        verification(dict(row), keys, ASSISTANT)
        for row in connection.execute(
            "SELECT * FROM agent_messages WHERE to_agent=? ORDER BY created_at DESC,id LIMIT ?",
            (ASSISTANT, limit),
        )
    ]
    return {
        "policy": POLICY,
        "messages": [row["message"] for row in checked if row["verified"]],
        "rejected": [row for row in checked if not row["verified"]],
    }


def signed_message(
    keys: MessageKeys, sender: str, recipient: str, message_type: str,
    payload: dict, message_id: str | None = None,
) -> dict:
    try:
        text = json.dumps(payload, ensure_ascii=True, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as error:
        raise MessageRejected("PAYLOAD_JSON_INVALID") from error
    row = {
        "id": message_id or "MSG-" + uuid.uuid4().hex,
        "from_agent": sender, "to_agent": recipient, "message_type": message_type,
        "payload": text, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    envelope = _envelope(row)
    row["signature"] = _signature(envelope, keys.for_sender(sender))
    return row


def insert_signed(
    connection: sqlite3.Connection, keys: MessageKeys, sender: str, recipient: str,
    message_type: str, payload: dict, message_id: str | None = None,
) -> dict:
    row = signed_message(keys, sender, recipient, message_type, payload, message_id)
    _begin(connection)
    with connection:
        connection.execute(
            "INSERT INTO agent_messages(id,from_agent,to_agent,message_type,payload,signature,created_at) "
            "VALUES (:id,:from_agent,:to_agent,:message_type,:payload,:signature,:created_at)", row,
        )
    return row
