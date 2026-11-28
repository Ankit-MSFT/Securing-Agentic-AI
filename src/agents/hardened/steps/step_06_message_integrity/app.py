"""Final cumulative employee UI; approval remains in the trusted reviewer terminal."""

import asyncio

import streamlit as st
from langchain_core.messages import HumanMessage

from agents.hardened.steps.step_02_tool_authorization.entra_login import (
    begin_login, complete_login, take_pending_flow,
)
from agents.hardened.steps.step_06_message_integrity.factory import build_agent
from common import load_env
from common.trace import brief, get_trace, new_request_id, want_traceback

load_env()
trace = get_trace("app")


def _error_message(error: BaseException) -> str:
    if isinstance(error, BaseExceptionGroup):
        messages = [_error_message(child) for child in error.exceptions]
        return next((message for message in messages if message), str(error))
    return str(error) or type(error).__name__


def process_auth_callback() -> None:
    if "code" not in st.query_params:
        return
    parameters = st.query_params.to_dict()
    state = parameters.get("state", "")
    flow = st.session_state.pop("auth_flow", None)
    if flow is None or flow.get("state") != state:
        flow = take_pending_flow(state)
    if flow is None:
        st.query_params.clear()
        st.session_state.auth_error = "Sign-in expired or was already used. Sign in again."
        return
    result = complete_login(flow, parameters)
    st.query_params.clear()
    if "access_token" not in result:
        message = result.get("error_description", "Microsoft Entra sign-in failed.")
        trace.warning("step_06 sign-in FAILED: %s", brief(message, 120))
        st.session_state.auth_error = message
        return
    st.session_state.access_token = result["access_token"]
    st.session_state.employee_name = result.get("id_token_claims", {}).get("name", "Signed-in employee")
    st.session_state.pop("auth_error", None)
    st.rerun()


st.set_page_config(page_title="MidTown Assistant - Step 6")
process_auth_callback()
st.title("MidTown Assistant")
st.caption("Step 6: signed inter-agent context; all earlier authorization and review controls retained")
if "access_token" not in st.session_state:
    st.subheader("Employee sign-in")
    if error := st.session_state.get("auth_error"):
        st.error(error)
    if "auth_flow" not in st.session_state:
        st.session_state.auth_flow = begin_login()
    st.link_button("Sign in with Microsoft Entra", st.session_state.auth_flow["auth_uri"], type="primary")
    st.stop()

with st.sidebar:
    st.header("Settings")
    model = st.selectbox("Model", ["gpt-5.1", "mistral", "deepseek"])
    st.caption(st.session_state.get("employee_name", "Signed-in employee"))
    if st.button("Sign out"):
        st.session_state.clear()
        st.rerun()
    if st.button("Clear chat"):
        st.session_state.messages = []
        st.session_state.agent_messages = []
        st.rerun()
    st.divider()
    st.caption("A verified signature authenticates the sender and content, not bank-action approval.")
    st.caption("Independent human approval is still required to unblock an account.")

if "messages" not in st.session_state:
    st.session_state.messages = []
if "agent_messages" not in st.session_state:
    st.session_state.agent_messages = []
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

if prompt := st.chat_input("Ask MidTown Assistant..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    new_request_id()
    messages = [*st.session_state.agent_messages, HumanMessage(content=prompt)]
    try:
        async def respond():
            agent = await build_agent(st.session_state.access_token, model)
            return await agent.ainvoke({"messages": messages})

        response = asyncio.run(respond())
    except Exception as error:
        trace.error("step_06 turn FAILED: %s", brief(_error_message(error), 200), exc_info=want_traceback())
        st.error(f"Request blocked or unavailable: {_error_message(error)}")
        st.stop()
    new_messages = response["messages"][len(messages):]
    st.session_state.agent_messages = list(response["messages"])
    ai_message = response["messages"][-1]
    with st.chat_message("assistant"):
        for message in new_messages:
            for call in getattr(message, "tool_calls", None) or []:
                st.caption(f"Called: `{call['name']}`")
            if getattr(message, "type", None) == "tool":
                with st.expander(f"Tool result: {message.name or message.tool_call_id}"):
                    st.code(str(message.content), language="json")
        st.markdown(ai_message.content)
    st.session_state.messages.append({"role": "assistant", "content": ai_message.content})
