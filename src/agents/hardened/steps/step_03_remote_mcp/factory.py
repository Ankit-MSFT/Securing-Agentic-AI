"""Use the shared Step 1 agent against an explicitly configured remote MCP."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from agents.hardened.steps.step_01_authorization.factory import build_agent as build_shared_agent
from common import load_env


async def build_agent(access_token: str, model_name: str = "gpt-5.1"):
    load_env()
    endpoint = urlsplit(os.environ.get("MCP_SERVER_URL", ""))
    if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.password:
        raise ValueError("Step 2 requires MCP_SERVER_URL to be an HTTPS APIM MCP endpoint")
    return await build_shared_agent(access_token=access_token, model_name=model_name)