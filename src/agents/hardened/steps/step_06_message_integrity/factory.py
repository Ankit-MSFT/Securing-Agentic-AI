"""Step 5 raw-context host with cumulative Step 6 tools and prompt."""

import json
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.sessions import (
    DEFAULT_STREAMABLE_HTTP_SSE_READ_TIMEOUT, DEFAULT_STREAMABLE_HTTP_TIMEOUT,
    StreamableHttpConnection,
)
from langgraph.prebuilt import create_react_agent

from agents.hardened.steps.step_05_human_review.factory import (
    ReviewContextAgent, bank_mcp_http_config, PREVIOUS_PROMPT,
    SYSTEM_PROMPT_PATH as STEP5_PROMPT,
)
from agents.hardened.steps.step_05_human_review import storage as review_storage
from agents.hardened.steps.step_06_message_integrity import storage
from bank.database import DB_BACKEND
from common import get_llm

SYSTEM_PROMPT_PATH = Path(__file__).with_name("system_prompt.txt")


async def build_agent(access_token: str, model_name: str = "gpt-5.1"):
    if DB_BACKEND != "sqlite":
        raise RuntimeError("Step 6 requires a local SQLite bank.")
    context_id = uuid.uuid4().hex
    config = bank_mcp_http_config(access_token)
    endpoint = urlsplit(config["url"])
    if endpoint.scheme != "http" or endpoint.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError("Step 6 requires an HTTP MCP endpoint on the local loopback interface.")
    connection = StreamableHttpConnection(
        transport="streamable_http", url=config["url"],
        headers={**config["headers"], "X-Review-Context-Id": context_id},
        timeout=DEFAULT_STREAMABLE_HTTP_TIMEOUT, sse_read_timeout=DEFAULT_STREAMABLE_HTTP_SSE_READ_TIMEOUT,
        terminate_on_close=True, session_kwargs=None,
    )
    tools = await MultiServerMCPClient({"midtownbank": connection}).get_tools()
    named = {tool.name: tool for tool in tools}
    if not {"get_human_review", "get_human_review_policy", "get_agent_message_policy",
            "get_agent_message_verification"} <= named.keys():
        raise RuntimeError("The MCP endpoint is not the cumulative Step 6 server.")
    message_policy = json.loads(await named["get_agent_message_policy"].ainvoke({}))
    review_policy = json.loads(await named["get_human_review_policy"].ainvoke({}))
    if message_policy != storage.POLICY or review_policy != review_storage.review_policy():
        raise RuntimeError("MCP protocol does not match cumulative Step 6 / Step 5 v2.")
    prompt = "\n\n".join(path.read_text(encoding="utf-8") for path in (
        PREVIOUS_PROMPT, STEP5_PROMPT, SYSTEM_PROMPT_PATH,
    ))
    graph = create_react_agent(get_llm(model_name), tools, prompt=prompt)
    return ReviewContextAgent(graph, access_token, context_id)
