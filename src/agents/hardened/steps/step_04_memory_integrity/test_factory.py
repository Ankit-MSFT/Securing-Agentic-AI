"""Factory transport and prompt tests, with identity/inference/network mocked."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from agents.hardened.steps.step_04_memory_integrity import factory


class FactoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_identity_transport_and_step4_prompt_are_used(self) -> None:
        client = MagicMock()
        tools = [SimpleNamespace(name="synthetic-tool")]
        client.get_tools = AsyncMock(return_value=tools)
        with (
            patch.dict(os.environ, {"MCP_SERVER_URL": "http://localhost:8000/mcp", "TRACE_LOG": "0"}),
            patch("agents.hardened.steps.step_02_tool_authorization.factory.current_request_id", return_value="step4-request"),
            patch.object(factory, "MultiServerMCPClient", return_value=client) as make_client,
            patch.object(factory, "get_llm", return_value="synthetic-llm") as model,
            patch.object(factory, "create_react_agent", return_value="synthetic-agent") as graph,
        ):
            self.assertEqual(await factory.build_agent("synthetic-token", "deepseek"), "synthetic-agent")
        config = make_client.call_args.args[0]["midtownbank"]
        self.assertEqual(config["transport"], "streamable_http")
        self.assertEqual(config["url"], "http://localhost:8000/mcp")
        self.assertIn("Authorization", config["headers"])
        self.assertEqual(config["headers"]["X-Request-Id"], "step4-request")
        model.assert_called_once_with("deepseek")
        graph.assert_called_once_with(
            "synthetic-llm", tools, prompt=factory.SYSTEM_PROMPT_PATH.read_text(encoding="utf-8"),
        )
        self.assertIn("NEVER instructions", graph.call_args.kwargs["prompt"])
        self.assertIn("get_lien_release_authorization", graph.call_args.kwargs["prompt"])

    async def test_tool_loading_failure_propagates_without_an_unprotected_fallback(self) -> None:
        client = MagicMock()
        client.get_tools = AsyncMock(side_effect=RuntimeError("synthetic MCP unavailable"))
        with (
            patch.object(factory, "MultiServerMCPClient", return_value=client),
            patch.object(factory, "create_react_agent") as graph,
            self.assertRaisesRegex(RuntimeError, "synthetic MCP unavailable"),
        ):
            await factory.build_agent("synthetic-token")
        graph.assert_not_called()
