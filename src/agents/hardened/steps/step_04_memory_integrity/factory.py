"""Step 4 agent with the existing authenticated MCP transport."""

from pathlib import Path

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.sessions import (
    DEFAULT_STREAMABLE_HTTP_SSE_READ_TIMEOUT,
    DEFAULT_STREAMABLE_HTTP_TIMEOUT,
    StreamableHttpConnection,
)
from langgraph.prebuilt import create_react_agent

from agents.hardened.steps.step_02_tool_authorization.factory import bank_mcp_http_config
from common import get_llm
from common.trace import get_trace

SYSTEM_PROMPT_PATH = Path(__file__).with_name("system_prompt.txt")


async def build_agent(access_token: str, model_name: str = "gpt-5.1"):
    config = bank_mcp_http_config(access_token)
    connection = StreamableHttpConnection(
        transport="streamable_http", url=config["url"], headers=config["headers"],
        timeout=DEFAULT_STREAMABLE_HTTP_TIMEOUT,
        sse_read_timeout=DEFAULT_STREAMABLE_HTTP_SSE_READ_TIMEOUT,
        terminate_on_close=True, session_kwargs=None,
    )
    client = MultiServerMCPClient({"midtownbank": connection})
    tools = await client.get_tools()
    get_trace("factory").info("step_04 mcp tools loaded: %s", [tool.name for tool in tools])
    return create_react_agent(
        get_llm(model_name), tools, prompt=SYSTEM_PROMPT_PATH.read_text(encoding="utf-8"),
    )
