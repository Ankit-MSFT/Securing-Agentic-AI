"""Step 3 agent using the existing authenticated MCP transport."""

from pathlib import Path

from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent

from agents.hardened.steps.step_02_tool_authorization.factory import bank_mcp_http_config
from common import get_llm
from common.trace import get_trace

SYSTEM_PROMPT_PATH = Path(__file__).with_name("system_prompt.txt")


async def build_agent(access_token: str, model_name: str = "gpt-5.1"):
    client = MultiServerMCPClient({"midtownbank": bank_mcp_http_config(access_token)})
    tools = await client.get_tools()
    get_trace("factory").info("step_03 mcp tools loaded: %s", [tool.name for tool in tools])
    return create_react_agent(
        get_llm(model_name), tools,
        prompt=SYSTEM_PROMPT_PATH.read_text(encoding="utf-8"),
    )
