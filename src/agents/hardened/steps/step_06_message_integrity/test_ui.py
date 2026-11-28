"""Full-history, reset and surfaced-error checks for the final cumulative UI."""

from pathlib import Path
from unittest.mock import patch

from agents.hardened.steps.step_03_intent_guardrails import test_ui as previous
from agents.hardened.steps.step_06_message_integrity import factory


class ConversationTests(previous.ConversationTests):
    def setUp(self) -> None:
        entrypoint = patch.object(previous, "APP", Path(__file__).with_name("app.py"))
        entrypoint.start()
        self.addCleanup(entrypoint.stop)
        super().setUp()
        builder = patch.object(factory, "build_agent", self.builder)
        builder.start()
        self.addCleanup(builder.stop)
