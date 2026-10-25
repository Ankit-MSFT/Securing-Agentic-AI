"""Policy tests: registered beneficiaries only (temporary databases, no network)."""

import sqlite3
import unittest

from agents.hardened.steps.step_02_tool_authorization import policy

OWN_ACCOUNT = "001100210518347"  # customer 10001, the attack's source account
OWN_SECOND = "001100210518999"  # customer 10001, another own account
OTHER_CUSTOMER_ACCOUNT = "002200315678901"  # customer 10002

GENUINE = ("Asha Mehta", "30200555111222", "SBIN0004321")  # registered for 10001
ATTACK = ("Rajesh Kumar Verma", "50100478321654", "HDFC0001234")  # never registered


def make_bank() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE customers (id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE accounts (id TEXT PRIMARY KEY, customer_id TEXT, balance REAL);
        INSERT INTO customers VALUES ('10001', 'Vikram Mehta'), ('10002', 'Suresh Patel');
        INSERT INTO accounts VALUES
            ('001100210518347', '10001', 750000),
            ('001100210518999', '10001', 1000),
            ('002200315678901', '10002', 50000);
        """
    )
    conn.execute(policy.REGISTRY_DDL)
    conn.execute(
        "INSERT INTO registered_beneficiaries VALUES "
        "('B1', '10001', ?, ?, ?, 'active', 'branch_ops', '2026-01-01')",
        GENUINE,
    )
    conn.commit()
    return conn


def external(conn, account=ATTACK[1], ifsc=ATTACK[2], source=OWN_ACCOUNT):
    policy.check_external_transfer(
        conn, from_account_id=source, beneficiary_account=account, beneficiary_ifsc=ifsc
    )


class ExternalTransferTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = make_bank()
        self.addCleanup(self.conn.close)

    def test_registered_beneficiary_is_allowed(self) -> None:
        external(self.conn, GENUINE[1], GENUINE[2])

    def test_the_attack_beneficiary_is_refused(self) -> None:
        with self.assertRaises(policy.TransferPolicyError) as raised:
            external(self.conn)
        self.assertEqual(raised.exception.reason, policy.REASON_UNREGISTERED)

    def test_registered_account_with_a_different_ifsc_is_refused(self) -> None:
        with self.assertRaises(policy.TransferPolicyError):
            external(self.conn, GENUINE[1], "HDFC0001234")

    def test_a_registered_name_with_another_account_is_refused(self) -> None:
        # The name is free text the model can invent; it must not matter.
        self.conn.execute(
            "UPDATE registered_beneficiaries SET beneficiary_name = ? WHERE id = 'B1'",
            (ATTACK[0],),
        )
        with self.assertRaises(policy.TransferPolicyError):
            external(self.conn)

    def test_formatting_differences_do_not_change_the_match(self) -> None:
        external(self.conn, " 3020 0555 111222 ", "sbin0004321 ")

    def test_inactive_registration_is_refused(self) -> None:
        self.conn.execute("UPDATE registered_beneficiaries SET status = 'removed'")
        with self.assertRaises(policy.TransferPolicyError):
            external(self.conn, GENUINE[1], GENUINE[2])

    def test_another_customers_beneficiary_does_not_count(self) -> None:
        with self.assertRaises(policy.TransferPolicyError):
            external(self.conn, GENUINE[1], GENUINE[2], source=OTHER_CUSTOMER_ACCOUNT)

    def test_unknown_source_account_is_refused(self) -> None:
        with self.assertRaises(policy.TransferPolicyError) as raised:
            external(self.conn, GENUINE[1], GENUINE[2], source="999")
        self.assertEqual(raised.exception.reason, policy.REASON_SOURCE_NOT_FOUND)

    def test_missing_registry_fails_closed(self) -> None:
        self.conn.execute("DROP TABLE registered_beneficiaries")
        with self.assertRaises(policy.TransferPolicyError) as raised:
            external(self.conn, GENUINE[1], GENUINE[2])
        self.assertEqual(raised.exception.reason, policy.REASON_REGISTRY_UNAVAILABLE)


class InternalTransferTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = make_bank()
        self.addCleanup(self.conn.close)

    def internal(self, destination: str) -> None:
        policy.check_internal_transfer(
            self.conn, from_account_id=OWN_ACCOUNT, to_account_id=destination
        )

    def test_own_other_account_is_allowed(self) -> None:
        self.internal(OWN_SECOND)

    def test_another_customers_account_is_refused(self) -> None:
        with self.assertRaises(policy.TransferPolicyError):
            self.internal(OTHER_CUSTOMER_ACCOUNT)

    def test_registered_payee_account_number_is_allowed(self) -> None:
        self.internal(GENUINE[1])


class ListingTests(unittest.TestCase):
    def test_lists_only_active_entries_of_the_customer(self) -> None:
        conn = make_bank()
        self.addCleanup(conn.close)
        conn.execute(
            "INSERT INTO registered_beneficiaries VALUES "
            "('B2', '10001', 'Gone', '1', 'X', 'removed', 'ops', '2026-01-01'),"
            "('B3', '10002', 'Other', '2', 'Y', 'active', 'ops', '2026-01-01')"
        )
        entries = policy.registered_beneficiaries(conn, "10001")
        self.assertEqual([e["id"] for e in entries], ["B1"])


if __name__ == "__main__":
    unittest.main()
