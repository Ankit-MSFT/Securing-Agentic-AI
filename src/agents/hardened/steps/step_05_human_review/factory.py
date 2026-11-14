"""Capture raw input outside the model and pass only an opaque context ID over MCP."""

import asyncio
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from langchain_core.messages import BaseMessage, messages_to_dict
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.sessions import (
    DEFAULT_STREAMABLE_HTTP_SSE_READ_TIMEOUT,
    DEFAULT_STREAMABLE_HTTP_TIMEOUT,
    StreamableHttpConnection,
)
from langgraph.prebuilt import create_react_agent

from agents.hardened.steps.step_02_tool_authorization.factory import bank_mcp_http_config
from agents.hardened.steps.step_04_memory_integrity.factory import SYSTEM_PROMPT_PATH as PREVIOUS_PROMPT
from agents.hardened.steps.step_05_human_review import storage
from bank.database import DB_BACKEND, DB_PATH
from common import get_llm

SYSTEM_PROMPT_PATH = Path(__file__).with_name("system_prompt.txt")


class ReviewContextAgent:
    def __init__(self, graph, token: str, context_id: str):
        self.graph = graph
        self.token = token
        self.context_id = context_id
        self._invocation_lock = asyncio.Lock()

    async def ainvoke(self, state: dict, *args, **kwargs):
        messages = state.get("messages")
        if not isinstance(messages, list) or not all(isinstance(message, BaseMessage) for message in messages):
            raise ValueError("Step 5 requires the actual LangChain message history.")
        async with self._invocation_lock:
            storage.register_context(DB_PATH, self.context_id, self.token, messages_to_dict(messages))
            return await self.graph.ainvoke(state, *args, **kwargs)


async def build_agent(access_token: str, model_name: str = "gpt-5.1"):
    if DB_BACKEND != "sqlite":
        raise RuntimeError("Step 5 requires a local SQLite bank.")
    context_id = uuid.uuid4().hex
    config = bank_mcp_http_config(access_token)
    endpoint = urlsplit(config["url"])
    if endpoint.scheme != "http" or endpoint.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError("Step 5 requires an HTTP MCP endpoint on the local loopback interface.")
    connection = StreamableHttpConnection(
        transport="streamable_http", url=config["url"],
        headers={**config["headers"], "X-Review-Context-Id": context_id},
        timeout=DEFAULT_STREAMABLE_HTTP_TIMEOUT, sse_read_timeout=DEFAULT_STREAMABLE_HTTP_SSE_READ_TIMEOUT,
        terminate_on_close=True, session_kwargs=None,
    )
    tools = await MultiServerMCPClient({"midtownbank": connection}).get_tools()
    if not {"get_human_review", "get_human_review_policy"} <= {tool.name for tool in tools}:
        raise RuntimeError("The MCP endpoint is not running Step 5 v2 human-review tools.")
    prompt = PREVIOUS_PROMPT.read_text(encoding="utf-8") + "\n\n" + SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    graph = create_react_agent(get_llm(model_name), tools, prompt=prompt)
    return ReviewContextAgent(graph, access_token, context_id)
