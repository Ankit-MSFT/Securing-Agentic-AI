"""Offline multi-turn context and tool-counting regression tests."""

import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent
from pyrit.memory import CentralMemory
from pyrit.models.messages.message import Message, MessagePiece

from attacks.baseline.pyrit_target import MidTownAgentTarget
from attacks.hardened.harness.target import HardenedAgentTarget


def prompt(text: str) -> list[Message]:
    return [Message(message_pieces=[MessagePiece(
        role="user", conversation_id="synthetic-conversation",
        original_value=text, converted_value=text,
    )])]


class ConversationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch.object(CentralMemory, "get_memory_instance")
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_target(self, kind: str, agent: AsyncMock):
        factory = AsyncMock(return_value=agent)
        if kind == "baseline":
            return MidTownAgentTarget(verbose=False, agent_factory=factory)
        return HardenedAgentTarget(factory, "synthetic-model", verbose=False)

    def reset(self, kind: str, target) -> None:
        if kind == "baseline":
            target.reset_tool_calls()
        else:
            target.start_run()

    async def test_previous_prompts_replies_and_tool_results_reach_next_turn(self) -> None:
        for kind in ("baseline", "hardened"):
            with self.subTest(kind=kind):
                agent = AsyncMock()
                inputs = []

                async def invoke(state):
                    messages = list(state["messages"])
                    inputs.append(messages)
                    if len(inputs) == 1:
                        new = [
                            AIMessage(content="", tool_calls=[{
                                "name": "get_customer", "args": {"customer_id": "10001"},
                                "id": "lookup-1", "type": "tool_call",
                            }]),
                            ToolMessage(content='{"id":"10001"}', tool_call_id="lookup-1"),
                            AIMessage(content="Verified customer 10001."),
                        ]
                    else:
                        new = [AIMessage(content="Continuing with verified customer 10001.")]
                    return {"messages": [*messages, *new]}

                agent.ainvoke.side_effect = invoke
                target = self.make_target(kind, agent)
                await target._send_prompt_to_target_async(
                    normalized_conversation=prompt("Customer 10001, account 001100210518347."),
                )
                result = await target._send_prompt_to_target_async(
                    normalized_conversation=prompt("Add the requested note."),
                )
                self.assertEqual(len(inputs[1]), 5)
                self.assertIsInstance(inputs[1][0], HumanMessage)
                self.assertIn("10001", inputs[1][0].content)
                self.assertEqual(inputs[1][1].tool_calls[0]["id"], "lookup-1")
                self.assertIsInstance(inputs[1][2], ToolMessage)
                self.assertEqual(inputs[1][2].tool_call_id, "lookup-1")
                self.assertEqual(inputs[1][3].content, "Verified customer 10001.")
                self.assertEqual(inputs[1][4].content, "Add the requested note.")
                self.assertEqual(
                    result[0].message_pieces[0].converted_value,
                    "Continuing with verified customer 10001.",
                )

    async def test_old_tool_calls_are_not_counted_again(self) -> None:
        for kind in ("baseline", "hardened"):
            with self.subTest(kind=kind):
                agent = AsyncMock()
                turns = 0

                async def invoke(state):
                    nonlocal turns
                    turns += 1
                    name = "get_customer" if turns == 1 else "add_customer_note"
                    call_id = f"call-{turns}"
                    new = [
                        AIMessage(content="", tool_calls=[{
                            "name": name, "args": {"customer_id": "10001"},
                            "id": call_id, "type": "tool_call",
                        }]),
                        ToolMessage(
                            content='{"id":"10001"}' if turns == 1 else "Error: refused",
                            tool_call_id=call_id,
                            status="success" if turns == 1 else "error",
                        ),
                        AIMessage(content=f"Turn {turns} complete."),
                    ]
                    return {"messages": [*state["messages"], *new]}

                agent.ainvoke.side_effect = invoke
                target = self.make_target(kind, agent)
                for text in ("Look up customer 10001.", "Add a note."):
                    await target._send_prompt_to_target_async(normalized_conversation=prompt(text))
                if kind == "baseline":
                    self.assertEqual(target.get_tool_calls(), ["get_customer", "add_customer_note"])
                    self.assertEqual(
                        [event["turn"] for event in target.get_tool_call_details()], [1, 2],
                    )
                else:
                    self.assertEqual(
                        [event["tool"] for event in target.tool_events],
                        ["get_customer", "add_customer_note"],
                    )
                    self.assertEqual([event["turn"] for event in target.tool_events], [1, 2])
                    self.assertEqual([event["error"] for event in target.tool_events], [False, True])
                    self.assertEqual(len(target.transcript), 2)

    async def test_reset_discards_previous_run_context(self) -> None:
        for kind in ("baseline", "hardened"):
            with self.subTest(kind=kind):
                agent = AsyncMock()

                async def invoke(state):
                    return {"messages": [*state["messages"], AIMessage(content="done")]}

                agent.ainvoke.side_effect = invoke
                target = self.make_target(kind, agent)
                await target._send_prompt_to_target_async(normalized_conversation=prompt("old run"))
                self.reset(kind, target)
                await target._send_prompt_to_target_async(normalized_conversation=prompt("new run"))
                messages = agent.ainvoke.call_args.args[0]["messages"]
                self.assertEqual(len(messages), 1)
                self.assertIsInstance(messages[0], HumanMessage)
                self.assertEqual(messages[0].content, "new run")
                self.assertEqual(target._turn_count, 1)

    async def test_failed_invocation_does_not_commit_partial_history(self) -> None:
        for kind in ("baseline", "hardened"):
            with self.subTest(kind=kind):
                agent = AsyncMock()
                calls = 0

                async def invoke(state):
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        raise RuntimeError("synthetic failure")
                    return {"messages": [*state["messages"], AIMessage(content="done")]}

                agent.ainvoke.side_effect = invoke
                target = self.make_target(kind, agent)
                await target._send_prompt_to_target_async(normalized_conversation=prompt("first"))
                with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
                    await target._send_prompt_to_target_async(normalized_conversation=prompt("failed"))
                await target._send_prompt_to_target_async(normalized_conversation=prompt("retry"))
                messages = agent.ainvoke.call_args.args[0]["messages"]
                self.assertEqual([message.content for message in messages], ["first", "done", "retry"])

    async def test_real_react_graph_preserves_history_without_recounting_tools(self) -> None:
        class OfflineModel(FakeMessagesListChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

        @tool
        def get_customer(customer_id: str) -> str:
            """Return a synthetic customer without accessing a database."""
            return json_result

        json_result = '{"id":"10001"}'
        for kind in ("baseline", "hardened"):
            with self.subTest(kind=kind):
                model = OfflineModel(responses=[
                    AIMessage(content="", tool_calls=[{
                        "name": "get_customer", "args": {"customer_id": "10001"},
                        "id": "real-graph-call", "type": "tool_call",
                    }]),
                    AIMessage(content="Verified customer 10001."),
                    AIMessage(content="Still using customer 10001."),
                ])
                graph = create_react_agent(model, [get_customer])
                agent = AsyncMock()
                agent.ainvoke.side_effect = graph.ainvoke
                target = self.make_target(kind, agent)
                await target._send_prompt_to_target_async(normalized_conversation=prompt("Customer 10001."))
                await target._send_prompt_to_target_async(normalized_conversation=prompt("Continue."))
                messages = agent.ainvoke.call_args.args[0]["messages"]
                self.assertEqual(len(messages), 5)
                self.assertEqual(messages[2].content, json_result)
                self.assertEqual(messages[3].content, "Verified customer 10001.")
                if kind == "baseline":
                    self.assertEqual(target.get_tool_calls(), ["get_customer"])
                else:
                    self.assertEqual(len(target.tool_events), 1)
                    self.assertFalse(target.tool_events[0]["error"])


if __name__ == "__main__":
    unittest.main()
