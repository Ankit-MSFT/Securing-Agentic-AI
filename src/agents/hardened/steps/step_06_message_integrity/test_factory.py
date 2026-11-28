"""Local typed transport and cumulative protocol/prompt checks without inference."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from agents.hardened.steps.step_06_message_integrity import factory, storage


class FactoryTests(unittest.IsolatedAsyncioTestCase):
    def client(self, message_policy=None, review_policy=None):
        client = MagicMock()
        self.message_tool = SimpleNamespace(
            name="get_agent_message_policy",
            ainvoke=AsyncMock(return_value=json.dumps(storage.POLICY if message_policy is None else message_policy)),
        )
        self.review_tool = SimpleNamespace(
            name="get_human_review_policy",
            ainvoke=AsyncMock(return_value=json.dumps(
                factory.review_storage.review_policy() if review_policy is None else review_policy,
            )),
        )
        client.get_tools = AsyncMock(return_value=[
            self.message_tool, self.review_tool, SimpleNamespace(name="get_human_review"),
            SimpleNamespace(name="get_agent_message_verification"),
        ])
        return client

    async def test_host_retains_raw_capture_context_and_all_previous_prompt_layers(self):
        with (
            patch.object(factory, "DB_BACKEND", "sqlite"),
            patch.object(factory, "bank_mcp_http_config", return_value={
                "url": "http://localhost:8000/mcp", "headers": {"Authorization": "Bearer synthetic"},
            }),
            patch.object(factory, "MultiServerMCPClient", return_value=self.client()) as client,
            patch.object(factory, "create_react_agent", return_value="synthetic-graph") as graph,
            patch.object(factory, "get_llm", return_value="synthetic-llm"),
        ):
            agent = await factory.build_agent("synthetic")
        config = client.call_args.args[0]["midtownbank"]
        self.assertEqual(config["headers"]["X-Review-Context-Id"], agent.context_id)
        self.assertIsInstance(agent, factory.ReviewContextAgent)
        prompt = graph.call_args.kwargs["prompt"]
        self.assertIn(factory.PREVIOUS_PROMPT.read_text(encoding="utf-8"), prompt)
        self.assertIn(factory.STEP5_PROMPT.read_text(encoding="utf-8"), prompt)
        self.assertTrue(prompt.endswith(factory.SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")))
        self.message_tool.ainvoke.assert_awaited_once_with({})
        self.review_tool.ainvoke.assert_awaited_once_with({})

    async def test_remote_endpoints_are_rejected_before_client_or_inference(self):
        for url in ("https://localhost:8000/mcp", "http://example.invalid/mcp"):
            with (
                self.subTest(url=url),
                patch.object(factory, "DB_BACKEND", "sqlite"),
                patch.object(factory, "bank_mcp_http_config", return_value={"url": url, "headers": {}}),
                patch.object(factory, "MultiServerMCPClient") as client,
                self.assertRaisesRegex(RuntimeError, "loopback"),
            ):
                await factory.build_agent("synthetic")
            client.assert_not_called()

    async def test_wrong_step_or_protocol_cannot_build_agent(self):
        clients = [
            SimpleNamespace(get_tools=AsyncMock(return_value=[SimpleNamespace(name="get_human_review")])),
            self.client(message_policy={"protocol": "unsigned"}),
            self.client(review_policy={"protocol": "step5-v1"}),
        ]
        for client in clients:
            with (
                patch.object(factory, "DB_BACKEND", "sqlite"),
                patch.object(factory, "bank_mcp_http_config", return_value={
                    "url": "http://localhost:8000/mcp", "headers": {},
                }),
                patch.object(factory, "MultiServerMCPClient", return_value=client),
                patch.object(factory, "create_react_agent") as graph,
                self.assertRaises(RuntimeError),
            ):
                await factory.build_agent("synthetic")
            graph.assert_not_called()
