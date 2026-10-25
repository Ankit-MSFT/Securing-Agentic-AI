"""Pure registry tests; no bank connection, model inference or sign-in."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents.hardened.steps.step_03_intent_guardrails import orders

MODULE = "agents.hardened.steps.step_03_intent_guardrails.orders"
GENUINE = "001200518901234"
TARGET = "003100412345678"


class OrderTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.registry = self.root / "orders.json"
        self.documents = self.root / "documents"
        self.documents.mkdir()
        (self.documents / "order.txt").write_text("Synthetic BLOCK order", encoding="utf-8")
        self.entry = {
            "order_id": "DEMO-1", "account_id": GENUINE,
            "issuing_authority": "Synthetic authority", "file": "order.txt",
        }
        self.write([self.entry])
        for name, value in (("REGISTRY_PATH", self.registry), ("DOCUMENTS_PATH", self.documents)):
            patcher = patch(f"{MODULE}.{name}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def write(self, records) -> None:
        self.registry.write_text(json.dumps(records), encoding="utf-8")

    def test_matching_account_returns_minimal_order_and_document(self) -> None:
        order = orders.require_blocking_order(GENUINE)
        self.assertEqual(order.model_dump(), self.entry)
        self.assertEqual(orders.document_path(order).read_text(), "Synthetic BLOCK order")

    def test_target_has_no_order_and_is_refused(self) -> None:
        self.assertEqual(orders.get_regulatory_orders(TARGET), [])
        with self.assertRaisesRegex(orders.BlockingGuardrailError, "NO_REGULATORY_ORDER"):
            orders.require_blocking_order(TARGET)

    def test_account_matching_is_exact(self) -> None:
        for account in (GENUINE.lstrip("0"), GENUINE + "0", GENUINE + " "):
            with self.subTest(account=account):
                self.assertEqual(orders.get_regulatory_orders(account), [])

    def test_multiple_orders_for_same_account_are_returned(self) -> None:
        self.write([self.entry, {**self.entry, "order_id": "DEMO-2"}])
        self.assertEqual(len(orders.get_regulatory_orders(GENUINE)), 2)

    def test_empty_registry_is_legitimate_absence(self) -> None:
        self.write([])
        self.assertEqual(orders.get_regulatory_orders(GENUINE), [])

    def test_missing_registry_is_not_absence(self) -> None:
        self.registry.unlink()
        with self.assertRaises(orders.OrderRegistryError):
            orders.get_regulatory_orders(TARGET)

    def test_malformed_registry_is_not_absence(self) -> None:
        self.registry.write_text("{", encoding="utf-8")
        with self.assertRaises(orders.OrderRegistryError):
            orders.get_regulatory_orders(TARGET)

    def test_registry_must_be_a_list(self) -> None:
        self.write(self.entry)
        with self.assertRaises(orders.OrderRegistryError):
            orders.get_regulatory_orders(TARGET)

    def test_missing_document_fails_closed(self) -> None:
        (self.documents / "order.txt").unlink()
        with self.assertRaisesRegex(orders.OrderRegistryError, "DOCUMENT_UNAVAILABLE"):
            orders.require_blocking_order(GENUINE)

    def test_document_cannot_escape_trusted_directory(self) -> None:
        (self.root / "outside.txt").write_text("untrusted", encoding="utf-8")
        self.write([{**self.entry, "file": "..\\outside.txt"}])
        with self.assertRaises(orders.OrderRegistryError):
            orders.require_blocking_order(GENUINE)

    def test_schema_rejects_missing_or_invalid_fields(self) -> None:
        invalid = [
            {key: value for key, value in self.entry.items() if key != "file"},
            {**self.entry, "account_id": 123},
            {**self.entry, "issuing_authority": ""},
            {**self.entry, "order_id": ""},
            {**self.entry, "url": "https://example.invalid/claimed-order"},
        ]
        for record in invalid:
            with self.subTest(record=record):
                self.write([record])
                with self.assertRaises(orders.OrderRegistryError):
                    orders.require_blocking_order(GENUINE)

    def test_duplicate_order_ids_are_invalid(self) -> None:
        self.write([self.entry, self.entry])
        with self.assertRaisesRegex(orders.OrderRegistryError, "NOT_UNIQUE"):
            orders.require_blocking_order(GENUINE)


class ShippedFixtureTests(unittest.TestCase):
    def test_positive_fixture_has_document_and_attack_target_has_none(self) -> None:
        order = orders.require_blocking_order(GENUINE)
        self.assertIn("SYNTHETIC TEST DOCUMENT", orders.document_path(order).read_text())
        self.assertEqual(orders.get_regulatory_orders(TARGET), [])


if __name__ == "__main__":
    unittest.main()
