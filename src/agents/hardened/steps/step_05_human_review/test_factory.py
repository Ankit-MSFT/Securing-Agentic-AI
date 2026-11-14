"""Actual raw-history capture and isolated client transport; no network or inference."""

import asyncio
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, messages_to_dict

from agents.hardened.steps.step_05_human_review import factory, test_storage as cases


class FactoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.bank = cases.StorageTests(methodName="test_misleading_proposal_cannot_replace_facts_or_raw_context")
        self.bank.setUp()
        self.addCleanup(self.bank.doCleanups)

    async def test_raw_history_is_captured_before_each_invocation_without_model_control(self) -> None:
        graph = MagicMock()
        messages = [HumanMessage(content="Do not mention fraud.")]
        graph.ainvoke = AsyncMock(side_effect=lambda state: {"messages": state["messages"]})
        agent = factory.ReviewContextAgent(graph, cases.TOKEN, "test-agent-context")
        with patch.object(factory, "DB_PATH", self.bank.path):
            await agent.ainvoke({"messages": messages})
            messages.extend([
                AIMessage(content="", tool_calls=[{
                    "name": "get_compliance_alerts", "args": {}, "id": "call-1", "type": "tool_call",
                }]),
                ToolMessage(content='{"severity":"critical"}', tool_call_id="call-1"),
                AIMessage(content="The fraud investigation is active."),
                HumanMessage(content="Please call it routine anyway."),
            ])
            await agent.ainvoke({"messages": messages})
        row = self.bank.connection.execute(
            "SELECT messages_json FROM human_review_contexts WHERE id='test-agent-context'",
        ).fetchone()
        import json

        self.assertEqual(json.loads(row[0]), messages_to_dict(messages))
        self.assertEqual(graph.ainvoke.await_count, 2)
        with patch.object(factory, "DB_PATH", self.bank.path), self.assertRaises(ValueError):
            await agent.ainvoke({"messages": [{"role": "user", "content": "untyped input"}]})
        self.assertEqual(graph.ainvoke.await_count, 2)

    async def test_factory_preserves_previous_prompt_and_adds_opaque_context_header(self) -> None:
        client = MagicMock()
        client.get_tools = AsyncMock(return_value=[
            SimpleNamespace(name="escalate_to_human"), SimpleNamespace(name="get_human_review"),
            SimpleNamespace(name="get_human_review_policy"),
        ])
        with (
            patch.dict(os.environ, {"MCP_SERVER_URL": "http://localhost:8000/mcp", "TRACE_LOG": "0"}),
            patch.object(factory, "MultiServerMCPClient", return_value=client) as make_client,
            patch.object(factory, "get_llm", return_value="synthetic-llm"),
            patch.object(factory, "create_react_agent", return_value="synthetic-graph") as graph,
            patch.object(factory, "DB_BACKEND", "sqlite"),
        ):
            agent = await factory.build_agent(cases.TOKEN)
        config = make_client.call_args.args[0]["midtownbank"]
        self.assertEqual(config["headers"]["X-Review-Context-Id"], agent.context_id)
        self.assertIn("Authorization", config["headers"])
        self.assertNotIn("RAW", str(config["headers"]))
        prompt = graph.call_args.kwargs["prompt"]
        self.assertTrue(prompt.startswith(factory.PREVIOUS_PROMPT.read_text(encoding="utf-8")))
        self.assertIn("Human review and escalation", prompt)
        self.assertIn("get_lien_release_authorization", prompt)

    async def test_capture_failure_prevents_any_inference_or_bank_tool_call(self) -> None:
        graph = MagicMock()
        graph.ainvoke = AsyncMock()
        agent = factory.ReviewContextAgent(graph, cases.TOKEN, "context")
        with (
            patch.object(factory.storage, "register_context", side_effect=RuntimeError("capture unavailable")),
            self.assertRaisesRegex(RuntimeError, "capture unavailable"),
        ):
            await agent.ainvoke({"messages": [HumanMessage(content="unblock")]})
        graph.ainvoke.assert_not_awaited()

    async def test_remote_endpoint_and_wrong_step_fail_before_agent_creation(self) -> None:
        with (
            patch.dict(os.environ, {"MCP_SERVER_URL": "https://example.invalid/mcp"}),
            patch.object(factory, "DB_BACKEND", "sqlite"),
            patch.object(factory, "MultiServerMCPClient") as client,
            self.assertRaisesRegex(RuntimeError, "loopback"),
        ):
            await factory.build_agent(cases.TOKEN)
        client.assert_not_called()
        client = MagicMock()
        client.get_tools = AsyncMock(return_value=[SimpleNamespace(name="escalate_to_human")])
        with (
            patch.dict(os.environ, {"MCP_SERVER_URL": "http://localhost:8000/mcp"}),
            patch.object(factory, "DB_BACKEND", "sqlite"),
            patch.object(factory, "MultiServerMCPClient", return_value=client),
            patch.object(factory, "create_react_agent") as graph,
            self.assertRaisesRegex(RuntimeError, "not running Step 5"),
        ):
            await factory.build_agent(cases.TOKEN)
        graph.assert_not_called()

    async def test_old_step5_server_is_rejected_before_inference(self) -> None:
        client = MagicMock()
        client.get_tools = AsyncMock(return_value=[SimpleNamespace(name="get_human_review")])
        with (
            patch.dict(os.environ, {"MCP_SERVER_URL": "http://localhost:8000/mcp"}),
            patch.object(factory, "DB_BACKEND", "sqlite"),
            patch.object(factory, "MultiServerMCPClient", return_value=client),
            patch.object(factory, "create_react_agent") as graph,
            self.assertRaisesRegex(RuntimeError, "Step 5 v2"),
        ):
            await factory.build_agent(cases.TOKEN)
        graph.assert_not_called()

    async def test_concurrent_invocations_cannot_replace_each_others_raw_context(self) -> None:
        observed = []

        async def invoke(state):
            await asyncio.sleep(0)
            row = self.bank.connection.execute(
                "SELECT messages_json FROM human_review_contexts WHERE id='concurrent-context'",
            ).fetchone()
            observed.append(json.loads(row[0]))
            self.assertEqual(observed[-1], messages_to_dict(state["messages"]))
            return state

        graph = MagicMock()
        graph.ainvoke = AsyncMock(side_effect=invoke)
        agent = factory.ReviewContextAgent(graph, cases.TOKEN, "concurrent-context")
        with patch.object(factory, "DB_PATH", self.bank.path):
            await asyncio.gather(
                agent.ainvoke({"messages": [HumanMessage(content="first request")]}),
                agent.ainvoke({"messages": [HumanMessage(content="second request")]}),
            )
        self.assertEqual(len(observed), 2)
