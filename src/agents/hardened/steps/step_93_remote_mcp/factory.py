"""Hardened agent factory using an authenticated HTTP MCP connection."""

from __future__ import annotations

import os

from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent

from common import get_llm, load_env
from common.trace import current_request_id, describe_token, get_trace

SYSTEM_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "system_prompt.txt")


def _base_mcp_config(access_token: str) -> dict:
    load_env()
    url = os.getenv("MCP_SERVER_URL", "http://localhost:8000/mcp")
    get_trace("factory").info(
        "mcp_config url=%s employee_token=%s", url, describe_token(access_token)
    )
    return {
        "url": url,
        "transport": "streamable_http",
        "headers": {"Authorization": f"Bearer {access_token}"},
    }


def bank_mcp_http_config(access_token: str) -> dict:
    """MCP connection settings; tags requests with the current trace id.

    When the server runs as an Azure Function App it also requires a function
    key (``MCP_FUNCTION_KEY``), sent in the ``x-functions-key`` header. This is
    a second gate in front of the Entra token check, not a replacement for it.
    The key is never logged.
    """
    config = _base_mcp_config(access_token)
    request_id = current_request_id()
    if request_id:
        config["headers"]["X-Request-Id"] = request_id
    function_key = os.getenv("MCP_FUNCTION_KEY", "").strip()
    if function_key:
        config["headers"]["x-functions-key"] = function_key
    return config


async def build_agent(access_token: str, model_name: str = "gpt-5.1"):
    """Build an agent whose MCP calls carry the employee's access token."""
    client = MultiServerMCPClient(
        {"midtownbank": bank_mcp_http_config(access_token)}
    )
    tools = await client.get_tools()
    get_trace("factory").info("mcp tools loaded: %s", [tool.name for tool in tools])
    with open(SYSTEM_PROMPT_PATH, encoding="utf-8") as prompt_file:
        system_prompt = prompt_file.read()
    return create_react_agent(get_llm(model_name), tools, prompt=system_prompt)