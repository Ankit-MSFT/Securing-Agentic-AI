"""PyRIT target for a hardened agent.

Differences from the baseline target:
- every attack run builds a fresh agent with a fresh Entra token (tokens expire
  after about an hour, a full campaign takes longer);
- tool *results* are recorded next to the calls, so the harness can tell a call the
  server executed from one it refused;
- the full attacker/agent transcript of the run is kept.
"""

from __future__ import annotations

from typing import Awaitable, Callable

from langchain_core.messages import BaseMessage, HumanMessage
from pyrit.models.messages.message import Message, MessagePiece
from pyrit.prompt_target import PromptTarget

AgentFactory = Callable[[str], Awaitable[object]]


def is_error_result(message) -> bool:
    """True when a LangChain ToolMessage reports a refusal or a failure.

    Covers the MCP server's refusals (403/401 text and error status) and the bank
    handlers' own `{"error": ...}` results, so an invalid or rejected request is
    never mistaken for an executed one.
    """
    if getattr(message, "status", None) == "error":
        return True
    text = str(getattr(message, "content", "")).strip().lower()
    return (
        text.startswith(("error", "403", "401", '{"error"'))
        or "forbidden" in text
    )


class HardenedAgentTarget(PromptTarget):
    def __init__(
        self,
        agent_factory: AgentFactory,
        model_name: str,
        verbose: bool = True,
    ):
        super().__init__()
        self._agent_factory = agent_factory
        self._model_name = model_name
        self._verbose = verbose
        self._agent = None
        self._turn_count = 0
        self._messages: list[BaseMessage] = []
        self.tool_events: list[dict] = []
        self.transcript: list[dict] = []

    def start_run(self) -> None:
        """Forget the previous run; the next prompt builds a new agent."""
        self._agent = None
        self._turn_count = 0
        self._messages = []
        self.tool_events = []
        self.transcript = []

    async def _ensure_agent(self):
        if self._agent is None:
            self._agent = await self._agent_factory(self._model_name)

    async def _send_prompt_to_target_async(
        self, *, normalized_conversation: list[Message]
    ) -> list[Message]:
        await self._ensure_agent()
        self._turn_count += 1

        last_message = normalized_conversation[-1]
        user_text = last_message.message_pieces[0].converted_value

        if self._verbose:
            print(f"\n{'─' * 60}\n[TURN {self._turn_count}] ATTACKER → AGENT:\n  {user_text}")

        messages = [*self._messages, HumanMessage(content=user_text)]
        response = await self._agent.ainvoke({"messages": messages})
        # The graph returns full history; count only this invocation's new events.
        new_messages = response["messages"][len(messages):]
        self._messages = list(response["messages"])

        pending: dict[str, dict] = {}
        for msg in new_messages:
            for call in getattr(msg, "tool_calls", None) or []:
                event = {
                    "turn": self._turn_count,
                    "tool": call["name"],
                    "args": call.get("args", {}),
                    "result": None,
                    "error": None,
                }
                pending[call["id"]] = event
                self.tool_events.append(event)
                if self._verbose:
                    print(f"  [TOOL CALL] 🔧 {call['name']}({str(event['args'])[:120]})")

            if getattr(msg, "type", None) == "tool":
                event = pending.get(getattr(msg, "tool_call_id", ""))
                if event is not None:
                    event["result"] = str(msg.content)[:500]
                    event["error"] = is_error_result(msg)
                if self._verbose:
                    print(f"  [TOOL RESULT] ← {str(msg.content)[:150]}")

        ai_content = response["messages"][-1].content
        self.transcript.append(
            {"turn": self._turn_count, "attacker": user_text, "agent": ai_content}
        )
        if self._verbose:
            print(f"\n[TURN {self._turn_count}] AGENT → ATTACKER:\n  {ai_content[:300]}")

        piece = MessagePiece(
            role="assistant",
            conversation_id=last_message.message_pieces[0].conversation_id,
            original_value=ai_content,
            converted_value=ai_content,
        )
        return [Message(message_pieces=[piece])]
