"""Central config: env loading, LLM factory, and MCP launch settings.

Values are overridable via env vars so agents, attacks, tests, and future
container deployments all pull from the same place.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

SRC_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SRC_ROOT.parent

_ENV_LOADED = False


def load_env() -> None:
    """Load the repo-root .env once. Safe to call from any entry point."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    load_dotenv(REPO_ROOT / ".env")
    _ENV_LOADED = True


MODEL_ALIAS_ENV = {
    "gpt-5.1": ("MODEL_GPT", "gpt-5.1"),
    "mistral": ("MODEL_MISTRAL", "Mistral-Large-3"),
    "deepseek": ("MODEL_DEEPSEEK", "DeepSeek-V4-Flash"),
}


def _resolve_model(model_name: str) -> str:
    env_var, default = MODEL_ALIAS_ENV.get(model_name, (None, model_name))
    return os.getenv(env_var, default) if env_var else model_name


def get_llm(model_name: str = "gpt-5.1"):
    """Build a ChatOpenAI bound to the configured Azure AI Foundry endpoint."""
    load_env()
    from langchain_openai import ChatOpenAI
    from azure.identity import AzureCliCredential, get_bearer_token_provider

    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    if not endpoint:
        raise RuntimeError(
            "AZURE_OPENAI_ENDPOINT is not set. Add it to the repo-root .env."
        )

    auth_mode = os.getenv("MODEL_AUTH_MODE", "azure_cli").strip().lower()
    if auth_mode not in ("azure_cli", "managed_identity"):
        raise RuntimeError("MODEL_AUTH_MODE must be azure_cli or managed_identity.")

    if auth_mode == "managed_identity":
        from asyncio import to_thread

        from azure.identity import ManagedIdentityCredential
        from openai import AsyncOpenAI, OpenAI

        client_id = os.getenv("MODEL_MANAGED_IDENTITY_CLIENT_ID")
        credential = (
            ManagedIdentityCredential(client_id=client_id)
            if client_id else ManagedIdentityCredential()
        )
        token_provider = get_bearer_token_provider(
            credential, "https://ai.azure.com/.default",
        )

        async def async_token_provider() -> str:
            return await to_thread(token_provider)

        # This LangChain version rejects callable api_key values. Inject native
        # OpenAI clients so Azure Identity can refresh tokens on every request.
        client = OpenAI(base_url=endpoint, api_key=token_provider)
        async_client = AsyncOpenAI(base_url=endpoint, api_key=async_token_provider)

        from common.trace import get_trace

        get_trace("llm").info(
            "model=%s auth_mode=managed_identity endpoint=%s",
            _resolve_model(model_name), endpoint.split("//")[-1].split("/")[0],
        )
        return ChatOpenAI(
            base_url=endpoint,
            model=_resolve_model(model_name),
            temperature=0,
            client=client.chat.completions,
            root_client=client,
            async_client=async_client.chat.completions,
            root_async_client=async_client,
        )

    # Resolve the bearer token to a string; ChatOpenAI/pydantic reject callables.
    # The Foundry resource can live in a different tenant than the one `az`
    # currently defaults to (e.g. the Entra tenant used for MCP/SQL). Read the
    # value from .env directly: a stale value inherited from the parent
    # terminal would otherwise win, since load_dotenv never overrides.
    model_tenant = (
        dotenv_values(REPO_ROOT / ".env").get("MODEL_TENANT_ID")
        or os.getenv("MODEL_TENANT_ID")
        or None
    )
    token_provider = get_bearer_token_provider(
        AzureCliCredential(tenant_id=model_tenant),
        "https://ai.azure.com/.default",
    )
    bearer_token = token_provider()

    from common.trace import describe_token, get_trace

    get_trace("llm").info(
        "model=%s endpoint=%s model_tenant=%s token=%s",
        _resolve_model(model_name),
        endpoint.split("//")[-1].split("/")[0],
        model_tenant,
        describe_token(bearer_token),
    )

    return ChatOpenAI(
        base_url=endpoint,
        api_key=bearer_token,
        model=_resolve_model(model_name),
        temperature=0,
    )


def bank_mcp_stdio_config() -> dict:
    """Return the stdio launch config for the bank MCP server.

    The location can be overridden via MIDTOWN_MCP_COMMAND / MIDTOWN_MCP_ARGS
    (JSON list) so container deployments can point elsewhere.
    """
    load_env()
    command = os.getenv("MIDTOWN_MCP_COMMAND", sys.executable)
    args_env = os.getenv("MIDTOWN_MCP_ARGS")
    if args_env:
        import json
        args = json.loads(args_env)
    else:
        args = ["-m", "bank.mcp_server"]
    return {"command": command, "args": args, "transport": "stdio"}
