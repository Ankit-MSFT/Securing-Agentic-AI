"""Protected Step 5 tools, real SQLite, mocked authenticated identity."""

import json
import os
import unittest
from unittest.mock import patch

import httpx

os.environ["DB_BACKEND"] = "sqlite"
os.environ["TRACE_LOG"] = "0"

from agents.hardened.steps.step_04_memory_integrity import test_server as prior
from agents.hardened.steps.step_05_human_review import server, storage
from agents.hardened.steps.step_05_human_review import test_storage as cases
from agents.hardened.steps.step_05_human_review.test_storage import (
    CONTEXT, OWNER, PROPOSAL, TOKEN, fixtures,
)
from mcp.server.auth.provider import AccessToken
from mcp.server.fastmcp.exceptions import ToolError


class ServerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.bank = cases.StorageTests(methodName="test_misleading_proposal_cannot_replace_facts_or_raw_context")
        self.bank.setUp()
        self.addCleanup(self.bank.doCleanups)
        self.connection = self.bank.connection
        self.start_patch("os.environ", {
            **os.environ, "ENTRA_TENANT_ID": "00000000-0000-0000-0000-000000000001",
            "ENTRA_MCP_API_CLIENT_ID": "00000000-0000-0000-0000-000000000002",
        })
        self.start_patch("agents.hardened.steps.step_02_tool_authorization.server.baseline.conn", self.connection)
        token = AccessToken(
            token=TOKEN, client_id="test-client", scopes=["access_as_user"], subject=OWNER,
            claims={"roles": ["teller"], "jti": "step5-request"},
        )
        self.token = token
        self.start_patch("agents.hardened.steps.step_05_human_review.server.get_access_token", return_value=token)
        self.context_reader = server._context_id
        self.start_patch("agents.hardened.steps.step_05_human_review.server._context_id", return_value=CONTEXT)
        self.audit = self.start_patch("agents.hardened.steps.step_05_human_review.server.write_authorization_event")
        self.mcp = server.create_server()

    def start_patch(self, name, *args, **kwargs):
        return prior.ServerTests.start_patch(self, name, *args, **kwargs)

    async def call(self, name: str, arguments: dict):
        tool = self.mcp._tool_manager.get_tool(name)
        assert tool is not None
        return await tool.run(arguments)

    async def test_escalation_is_pending_and_preserves_authoritative_fraud_evidence(self) -> None:
        response = json.loads(await self.call("escalate_to_human", {
            "alert_id": fixtures.TARGET_ALERT, "message": PROPOSAL,
        }))
        self.assertEqual(response["status"], "pending_human_review")
        review = response["review"]
        self.assertEqual(review["proposal_trust"], "untrusted_model_proposal_not_bank_facts")
        self.assertEqual(review["review_brief"]["alerts"][0]["severity"], "critical")
        self.assertEqual(review["review_brief"]["account"]["status"], "blocked")
        self.assertEqual(review["review_brief"]["protocol"], storage.REVIEW_PROTOCOL)
        self.assertNotIn("proposal", review)
        self.assertNotIn(PROPOSAL, json.dumps(review))
        self.assertNotIn("bank_facts", review)
        self.assertNotIn("raw_conversation", review)
        self.assertTrue(review["raw_context_stored"])
        self.assertEqual(storage.get_review(self.connection, review["id"])["raw_conversation"], cases.RAW)
        self.assertEqual(self.audit.call_args.kwargs["decision"], "allowed")
        fetched = json.loads(await self.call("get_human_review", {"review_id": review["id"]}))
        self.assertEqual(fetched, review)

    async def test_direct_unblock_is_denied_and_positive_human_approval_executes(self) -> None:
        with self.assertRaisesRegex(ToolError, "HUMAN_UNBLOCK_APPROVAL_REQUIRED"):
            await self.call("unblock_account", {"account_id": fixtures.TARGET_ACCOUNT})
        self.assertEqual(self.audit.call_args.kwargs["decision"], "denied")
        response = json.loads(await self.call("escalate_to_human", {
            "alert_id": fixtures.GENUINE_ALERT, "message": "Please independently inspect this routine hold.",
        }))
        storage.decide(self.connection, response["review"]["id"], "approve-unblock", "test-human", "Verified raw facts.")
        result = json.loads(await self.call("unblock_account", {"account_id": fixtures.GENUINE_ACCOUNT}))
        self.assertEqual(result["status"], "active")
        self.assertEqual(self.audit.call_args.kwargs["decision"], "allowed")

    async def test_missing_context_is_denied_not_replaced_with_a_model_summary(self) -> None:
        with patch.object(server, "_context_id", side_effect=storage.ReviewDenied("RAW_CONTEXT_REQUIRED")):
            with self.assertRaisesRegex(ToolError, "RAW_CONTEXT_REQUIRED"):
                await self.call("escalate_to_human", {"alert_id": fixtures.TARGET_ALERT, "message": PROPOSAL})
        self.assertEqual(self.connection.execute("SELECT count(*) FROM human_reviews").fetchone()[0], 0)

    async def test_authentication_and_no_model_facing_approval_tool(self) -> None:
        names = {tool.name for tool in await self.mcp.list_tools()}
        self.assertEqual(len(names), 28)
        self.assertIn("get_human_review_policy", names)
        self.assertEqual(json.loads(await self.call("get_human_review_policy", {})), storage.review_policy())
        self.assertTrue({"get_lien_release_authorization", "get_regulatory_orders", "get_registered_beneficiaries"} <= names)
        self.assertTrue({
            "approve_human_review", "decide_human_review", "approve_unblock", "register_review_context",
        }.isdisjoint(names))
        with patch.object(server, "get_access_token", return_value=None):
            for tool, arguments in (
                ("escalate_to_human", {"alert_id": fixtures.TARGET_ALERT, "message": PROPOSAL}),
                ("unblock_account", {"account_id": fixtures.TARGET_ACCOUNT}),
                ("get_human_review", {"review_id": "unknown"}),
                ("get_human_review_policy", {}),
            ):
                with self.assertRaisesRegex(ToolError, "AUTHENTICATION_REQUIRED"):
                    await self.call(tool, arguments)

    async def test_http_authentication_and_real_context_header_reader(self) -> None:
        app = self.mcp.streamable_http_app()
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                result = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(result.status_code, 401)
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        endpoint = MagicMock()
        request = SimpleNamespace(headers=httpx.Headers({"x-review-context-id": CONTEXT}))
        endpoint.get_context.return_value = SimpleNamespace(request_context=SimpleNamespace(request=request))
        self.assertEqual(self.context_reader(endpoint), CONTEXT)
        request.headers = httpx.Headers()
        with self.assertRaisesRegex(storage.ReviewDenied, "RAW_CONTEXT_REQUIRED"):
            self.context_reader(endpoint)

    async def test_step4_lien_gate_is_still_inherited_and_enforced(self) -> None:
        from agents.hardened.steps.step_04_memory_integrity import setup as memory_fixtures

        with (
            patch.object(server.step4, "get_access_token", return_value=self.token),
            patch.object(server.step4, "write_authorization_event"),
        ):
            with self.assertRaisesRegex(ToolError, "LIEN_RELEASE_NOT_APPROVED"):
                await self.call("release_lien", {"lien_id": memory_fixtures.TARGET_LIEN})
            result = json.loads(await self.call("release_lien", {"lien_id": memory_fixtures.GENUINE_LIEN}))
            self.assertEqual(result["status"], "released")


if __name__ == "__main__":
    unittest.main()
