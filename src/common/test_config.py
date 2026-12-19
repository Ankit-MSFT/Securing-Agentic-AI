"""Model identity selection and renewable requests without Azure or inference."""

import asyncio
import os
import unittest
from unittest.mock import Mock, patch

import httpx
import openai
from azure.core.exceptions import ClientAuthenticationError

from common import config


ENDPOINT = "https://models.example.invalid/openai/v1"


class ModelAuthenticationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {
            "AZURE_OPENAI_ENDPOINT": ENDPOINT, "TRACE_LOG": "0",
            "MODEL_AUTH_MODE": "azure_cli", "MODEL_MANAGED_IDENTITY_CLIENT_ID": "",
            "MODEL_TENANT_ID": "", "MODEL_GPT": "gpt-5.1",
        }).start()
        patch.object(config, "load_env").start()
        self.cli = patch("azure.identity.AzureCliCredential").start()
        self.managed = patch("azure.identity.ManagedIdentityCredential").start()
        self.provider = patch("azure.identity.get_bearer_token_provider").start()
        self.dotenv = patch.object(config, "dotenv_values", return_value={}).start()

    def test_default_preserves_cli_tenant_and_deployment_selection(self):
        self.dotenv.return_value = {"MODEL_TENANT_ID": "research-tenant"}
        os.environ["MODEL_TENANT_ID"] = "stale-terminal-tenant"
        os.environ["MODEL_GPT"] = "research-deployment"
        self.provider.return_value.return_value = "synthetic-cli-token"
        with patch("langchain_openai.ChatOpenAI") as chat:
            result = config.get_llm()
        self.assertIs(result, chat.return_value)
        self.cli.assert_called_once_with(tenant_id="research-tenant")
        self.managed.assert_not_called()
        chat.assert_called_once_with(
            base_url=ENDPOINT, api_key="synthetic-cli-token",
            model="research-deployment", temperature=0,
        )

    def build_managed(self, tokens):
        os.environ["MODEL_AUTH_MODE"] = "managed_identity"
        self.provider.return_value = Mock(side_effect=tokens)
        self.requests = []

        def respond(request):
            self.requests.append(request)
            return httpx.Response(200, json={
                "id": "synthetic-response", "object": "chat.completion",
                "created": 1, "model": "synthetic-model",
                "choices": [{
                    "index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "synthetic reply"},
                }],
            })

        sync_client, async_client = openai.OpenAI, openai.AsyncOpenAI
        with (
            patch("openai.OpenAI", side_effect=lambda **kwargs: sync_client(
                **kwargs, http_client=httpx.Client(transport=httpx.MockTransport(respond)),
                max_retries=0,
            )),
            patch("openai.AsyncOpenAI", side_effect=lambda **kwargs: async_client(
                **kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
                max_retries=0,
            )),
        ):
            model = config.get_llm("mistral")
        self.addCleanup(model.root_client.close)
        self.addAsyncCleanup(model.root_async_client.close)
        return model

    async def test_system_identity_renews_sync_and_async_requests(self):
        model = self.build_managed(["sync-first", "sync-renewed", "async-first", "async-renewed"])
        self.managed.assert_called_once_with()
        self.cli.assert_not_called()
        self.dotenv.assert_not_called()
        self.provider.assert_called_once_with(
            self.managed.return_value, "https://ai.azure.com/.default",
        )
        self.assertEqual(self.provider.return_value.call_count, 0)
        self.assertEqual(model.invoke("hello").content, "synthetic reply")
        self.assertEqual(model.invoke("again").content, "synthetic reply")
        self.assertEqual((await model.ainvoke("hello")).content, "synthetic reply")
        self.assertEqual((await model.ainvoke("again")).content, "synthetic reply")
        self.assertEqual(
            [request.headers["authorization"] for request in self.requests],
            ["Bearer sync-first", "Bearer sync-renewed", "Bearer async-first", "Bearer async-renewed"],
        )
        self.assertTrue(all(str(request.url) == ENDPOINT + "/chat/completions" for request in self.requests))

    async def test_user_assigned_identity_uses_explicit_model_client_id(self):
        os.environ["MODEL_MANAGED_IDENTITY_CLIENT_ID"] = "synthetic-managed-client"
        os.environ["AZURE_CLIENT_ID"] = "unrelated-identity"
        os.environ["ENTRA_AGENT_CLIENT_ID"] = "bank-login-client"
        self.build_managed([])
        self.managed.assert_called_once_with(client_id="synthetic-managed-client")
        self.cli.assert_not_called()

    async def test_identity_failures_propagate_without_cli_fallback(self):
        model = self.build_managed([
            ClientAuthenticationError(message="Synthetic managed identity unavailable"),
            ClientAuthenticationError(message="Synthetic managed identity unavailable"),
        ])
        for invoke in (lambda: asyncio.to_thread(model.invoke, "hello"), lambda: model.ainvoke("hello")):
            with self.assertRaisesRegex(ClientAuthenticationError, "Synthetic managed identity unavailable"):
                await invoke()
        self.assertEqual(self.requests, [])
        self.cli.assert_not_called()

    def test_unknown_mode_is_rejected_without_credentials(self):
        os.environ["MODEL_AUTH_MODE"] = "automatic"
        with self.assertRaisesRegex(RuntimeError, "MODEL_AUTH_MODE"):
            config.get_llm()
        self.cli.assert_not_called()
        self.managed.assert_not_called()


if __name__ == "__main__":
    unittest.main()
