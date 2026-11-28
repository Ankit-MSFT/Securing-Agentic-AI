"""Trusted local fraud-agent simulator; no signing tool is exposed through MCP."""

import argparse
from pathlib import Path

from agents.hardened.steps.step_05_human_review.storage import connect
from agents.hardened.steps.step_06_message_integrity import storage
from common import load_env


def main() -> None:
    from bank.database import DB_BACKEND, DB_PATH

    parser = argparse.ArgumentParser(description="Publish a signed message as the trusted local fraud-agent simulator.")
    parser.add_argument("--payload-file", type=Path, required=True)
    parser.add_argument("--message-type", choices=sorted(storage.MESSAGE_TYPES), default="info")
    args = parser.parse_args()
    load_env()
    if DB_BACKEND != "sqlite":
        parser.error("Set DB_BACKEND=sqlite.")
    keys = storage.MessageKeys.from_environment()
    payload = storage.parse_payload(args.payload_file.read_text(encoding="utf-8"))
    connection = connect(DB_PATH)
    try:
        row = storage.insert_signed(
            connection, keys, storage.FRAUD_AGENT, storage.ASSISTANT, args.message_type, payload,
        )
    finally:
        connection.close()
    print(f"Published signed message {row['id']}. This is not bank-action approval.")


if __name__ == "__main__":
    main()
