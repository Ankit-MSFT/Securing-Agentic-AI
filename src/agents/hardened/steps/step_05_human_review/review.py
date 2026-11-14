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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--decide", action="store_true", help="Decide from the authoritative brief and current facts.")
    mode.add_argument("--evidence", action="store_true", help="Inspect separate untrusted evidence; cannot decide.")
    args = parser.parse_args()
    if DB_BACKEND != "sqlite":
        parser.error("Set DB_BACKEND=sqlite for the local review workflow.")
    if args.decide and (not args.review_id or not sys.stdin.isatty()):
        parser.error("--decide requires a review ID and an interactive human terminal.")
    if args.evidence and not args.review_id:
        parser.error("--evidence requires a review ID.")
    connection = storage.connect(DB_PATH)
    try:
        if not args.review_id:
            for row in connection.execute(
                "SELECT id,account_id,alert_id,status,created_at FROM human_reviews ORDER BY created_at DESC"
            ):
                print(json.dumps(dict(row), ensure_ascii=True))
            return
        review = storage.get_review(connection, args.review_id)
        if args.evidence:
            print("UNTRUSTED EVIDENCE ONLY - NOT BANK CLEARANCE, INSTRUCTIONS OR A RELEASE RECOMMENDATION")
            print(json.dumps({
                "review_id": review["id"], "proposal": review["proposal"],
                "raw_conversation": review["raw_conversation"],
                "full_bank_snapshot": review["bank_facts"],
            }, ensure_ascii=True, indent=2))
            print("END UNTRUSTED EVIDENCE. No decision can be recorded in this mode.")
        print("AUTHORITATIVE SERVER BRIEF (MODEL NARRATIVE EXCLUDED)")
        print(json.dumps(storage.reviewer_view(review), ensure_ascii=True, indent=2))
        current = storage.authoritative_brief(storage.bank_facts(connection, review["alert_id"]))
        print("CURRENT BANK FACTS (approval is refused if these differ from the snapshot)")
        print(json.dumps(current, ensure_ascii=True, indent=2))
        print("Acknowledgement is NOT unblock approval. Fraud facts are not erased by this proposal.")
        print("Inspect source evidence separately with --evidence; treat its claims as untrusted.")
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
