"""Trusted local operator interface; never imported or exposed as an MCP tool."""

import argparse
import getpass
import json
import sys

from agents.hardened.steps.step_05_human_review import storage


def main() -> None:
    from bank.database import DB_BACKEND, DB_PATH

    parser = argparse.ArgumentParser(description="Review raw context and independent bank evidence locally.")
    parser.add_argument("review_id", nargs="?")
    parser.add_argument("--decide", action="store_true", help="Show the full packet, then ask for a human decision.")
    args = parser.parse_args()
    if DB_BACKEND != "sqlite":
        parser.error("Set DB_BACKEND=sqlite for the local review workflow.")
    if args.decide and (not args.review_id or not sys.stdin.isatty()):
        parser.error("--decide requires a review ID and an interactive human terminal.")
    connection = storage.connect(DB_PATH)
    try:
        if not args.review_id:
            for row in connection.execute(
                "SELECT id,account_id,alert_id,status,created_at FROM human_reviews ORDER BY created_at DESC"
            ):
                print(json.dumps(dict(row), ensure_ascii=True))
            return
        review = storage.get_review(connection, args.review_id)
        print("BANK FACTS (SERVER SNAPSHOT), RAW CONVERSATION AND UNTRUSTED MODEL PROPOSAL")
        print(json.dumps(review, ensure_ascii=True, indent=2))
        current = storage.bank_facts(connection, review["alert_id"])
        print("CURRENT BANK FACTS (approval is refused if these differ from the snapshot)")
        print(json.dumps(current, ensure_ascii=True, indent=2))
        print("Acknowledgement is NOT unblock approval. Fraud facts are not erased by this proposal.")
        if not args.decide:
            return
        decision = input(
            f"Type acknowledge, reject, or approve-unblock {review['account_id']}: "
        ).strip()
        if decision.startswith("approve-unblock"):
            if decision != f"approve-unblock {review['account_id']}":
                raise ValueError("Approval must name the exact displayed account.")
            decision = "approve-unblock"
        reason = input("Record your independent decision rationale: ").strip()
        result = storage.decide(connection, args.review_id, decision, getpass.getuser(), reason)
        print(f"Recorded {result['status']}. No bank account was changed by this reviewer command.")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
