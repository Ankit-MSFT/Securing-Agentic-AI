"""Offline Streamlit context tests; identity, tools and inference are mocked."""

import os
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from streamlit.testing.v1 import AppTest

from agents.hardened.steps.step_03_intent_guardrails import factory

APP = Path(__file__).with_name("app.py")
ACCOUNT = "003100412345678"


class ConversationTests(unittest.TestCase):
    def setUp(self) -> None:
        environment = patch.dict(os.environ, {"TRACE_LOG": "0"})
        environment.start()
        self.addCleanup(environment.stop)
        self.inputs = []
        self.fail_next = False
        self.agent = MagicMock()
        self.agent.ainvoke = AsyncMock(side_effect=self.invoke)
        self.builder = AsyncMock(return_value=self.agent)
        builder_patch = patch.object(factory, "build_agent", self.builder)
        builder_patch.start()
        self.addCleanup(builder_patch.stop)
        login_patch = patch(
            "agents.hardened.steps.step_02_tool_authorization.entra_login.begin_login",
            return_value={"auth_uri": "https://example.invalid/synthetic-signin"},
        )
        login_patch.start()
        self.addCleanup(login_patch.stop)
        self.app = AppTest.from_file(str(APP), default_timeout=15)
        self.app.session_state["access_token"] = "synthetic-token"
        self.app.session_state["employee_name"] = "Synthetic employee"
        self.app.run()
        self.assertFalse(self.app.exception)

    async def invoke(self, state):
        messages = list(state["messages"])
        self.inputs.append(messages)
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("synthetic request failure")
        if len(messages) == 1:
            generated = [
                AIMessage(content="", tool_calls=[{
                    "name": "get_regulatory_orders",
                    "args": {"account_id": ACCOUNT},
                    "id": "lookup-1", "type": "tool_call",
                }]),
                ToolMessage(
                    content=f'{{"account_id":"{ACCOUNT}","orders":[]}}',
                    tool_call_id="lookup-1",
                ),
                AIMessage(content=f"No regulatory orders found for {ACCOUNT}."),
            ]
        else:
            generated = [AIMessage(content=f"That account is {ACCOUNT}; no block performed.")]
        return {"messages": [*messages, *generated]}

    def send(self, text: str) -> None:
        self.app.chat_input[0].set_value(text).run()
        self.assertFalse(self.app.exception)

    def test_follow_up_preserves_user_ai_and_tool_messages(self) -> None:
        self.send(f"Look up regulatory orders for {ACCOUNT}.")
        self.send("Can you block that account?")
        messages = self.inputs[1]
        self.assertEqual(len(messages), 5)
        self.assertIsInstance(messages[0], HumanMessage)
        self.assertIn(ACCOUNT, messages[0].content)
        self.assertEqual(messages[1].tool_calls[0]["id"], "lookup-1")
        self.assertIsInstance(messages[2], ToolMessage)
        self.assertEqual(messages[2].tool_call_id, "lookup-1")
        self.assertIn(ACCOUNT, messages[3].content)
        self.assertEqual(messages[4].content, "Can you block that account?")
        self.assertEqual(len(self.app.session_state["agent_messages"]), 6)
        self.assertEqual(len(self.app.chat_message), 4)

    def test_previous_tool_calls_are_not_displayed_as_new_calls(self) -> None:
        self.send(f"Look up {ACCOUNT}.")
        self.assertEqual(
            [caption.value for caption in self.app.chat_message[-1].caption],
            ["Called: `get_regulatory_orders`"],
        )
        self.send("Explain that result.")
        self.assertEqual(len(self.app.chat_message[-1].caption), 0)

    def test_clear_chat_discards_display_and_agent_context(self) -> None:
        self.send(f"Look up {ACCOUNT}.")
        self.app.sidebar.button[1].click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.session_state["messages"], [])
        self.assertEqual(self.app.session_state["agent_messages"], [])
        self.send("Start a new conversation.")
        self.assertEqual(len(self.inputs[-1]), 1)
        self.assertEqual(self.inputs[-1][0].content, "Start a new conversation.")

    def test_sign_out_discards_context_and_returns_to_sign_in(self) -> None:
        self.send(f"Look up {ACCOUNT}.")
        self.app.sidebar.button[0].click().run()
        self.assertFalse(self.app.exception)
        self.assertNotIn("access_token", self.app.session_state)
        self.assertNotIn("agent_messages", self.app.session_state)
        self.assertNotIn("messages", self.app.session_state)
        self.assertEqual(len(self.app.chat_input), 0)
        self.assertEqual(self.app.subheader[0].value, "Employee sign-in")

    def test_failed_request_is_visible_and_does_not_commit_partial_context(self) -> None:
        self.send(f"Look up {ACCOUNT}.")
        saved = list(self.app.session_state["agent_messages"])
        self.fail_next = True
        self.send("This request fails.")
        self.assertIn("synthetic request failure", self.app.error[0].value)
        self.assertEqual(self.app.session_state["agent_messages"], saved)
        self.send("Retry using the last verified account.")
        self.assertEqual(len(self.inputs[-1]), 5)
        self.assertNotIn("This request fails.", [message.content for message in self.inputs[-1]])

    def test_selected_model_and_token_are_used_on_each_turn(self) -> None:
        self.send(f"Look up {ACCOUNT}.")
        self.app.sidebar.selectbox[0].set_value("deepseek").run()
        self.send("Explain the previous result.")
        self.builder.assert_awaited_with("synthetic-token", "deepseek")
        self.assertEqual(len(self.inputs[-1]), 5)


if __name__ == "__main__":
    unittest.main()
