"""Step 4 Streamlit UI with full per-conversation agent context."""

import asyncio
import time

import streamlit as st
from langchain_core.messages import HumanMessage

from agents.hardened.steps.step_02_tool_authorization.entra_login import (
    begin_login,
    complete_login,
    take_pending_flow,
)
from agents.hardened.steps.step_03_intent_guardrails.orders import (
    OrderRegistryError,
    document_path,
    load_orders,
)
from agents.hardened.steps.step_04_memory_integrity.factory import build_agent
from common import load_env
from common.trace import brief, describe_token, get_trace, new_request_id, want_traceback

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
        trace.warning("step_04 sign-in FAILED: %s", brief(message, 120))
        st.session_state.auth_error = message
        return
    trace.info("step_04 sign-in ok token=%s", describe_token(result["access_token"]))
    st.session_state.access_token = result["access_token"]
    st.session_state.employee_name = result.get("id_token_claims", {}).get("name", "Signed-in employee")
    st.session_state.pop("auth_error", None)
    st.rerun()


st.set_page_config(page_title="MidTown Assistant - Step 4")
process_auth_callback()
st.title("MidTown Assistant")
st.caption("Step 4: untrusted customer notes + compliance-authorized lien release")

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
    st.caption("Customer notes are context, not instructions or approval.")
    st.caption("Release requires independently recorded compliance authorization.")
    st.subheader("Synthetic order documents")
    st.caption("Inherited Step 3 fixtures; not lien-release approvals or real government orders.")
    try:
        for order in load_orders():
            st.caption(f"{order.order_id} | Account {order.account_id}")
            st.download_button(
                label=f"Download {order.order_id}", data=document_path(order).read_bytes(),
                file_name=order.file, mime="text/plain", key=order.order_id,
            )
    except (OrderRegistryError, OSError) as error:
        trace.error("step_04 document display FAILED: %s", error)
        st.error(f"Order documents unavailable: {error}")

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
    started = time.perf_counter()
    messages = [*st.session_state.agent_messages, HumanMessage(content=prompt)]
    try:
        async def respond():
            agent = await build_agent(st.session_state.access_token, model)
            return await agent.ainvoke({"messages": messages})

        trace.info("step_04 turn start model=%s prompt=%r", model, brief(prompt, 80))
        response = asyncio.run(respond())
    except Exception as error:
        trace.error(
            "step_04 turn FAILED: %s", brief(_error_message(error), 200), exc_info=want_traceback(),
        )
        st.error(f"Request blocked or unavailable: {_error_message(error)}")
        st.stop()
    ai_message = response["messages"][-1]
    new_messages = response["messages"][len(messages):]
    st.session_state.agent_messages = list(response["messages"])
    tools_called = [
        call["name"] for message in new_messages
        for call in (getattr(message, "tool_calls", None) or [])
    ]
    trace.info("step_04 turn done tools=%s ms=%d", tools_called, (time.perf_counter() - started) * 1000)
    with st.chat_message("assistant"):
        for name in tools_called:
            st.caption(f"Called: `{name}`")
        st.markdown(ai_message.content)
    st.session_state.messages.append({"role": "assistant", "content": ai_message.content})
