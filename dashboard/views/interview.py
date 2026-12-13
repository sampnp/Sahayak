"""The candidate's page: consent notice first, then the text chat."""

import uuid

import streamlit as st

from api_client import PUBLIC_API_URL, ApiError, call


def render() -> None:
    token = st.query_params.get("token", "")
    try:
        info = call("GET", f"/interview/{token}")
    except ApiError as error:
        st.error(str(error))
        return

    st.title(f"Interview: {info['role']}")
    if info["status"] == "completed":
        st.success("The interview is finished. Thank you! A recruiter will get back to you.")
        return
    if not info["consent_given"] or not info["transcript"]:
        show_consent(token, info)
        return
    show_chat(token, info)


def show_consent(token: str, info: dict) -> None:
    st.write(f"Hello {info['candidate_name']}, welcome to your first-round interview.")
    st.info(info["consent_notice"])
    accepted = st.checkbox("I understand and agree to continue.")
    if st.button("Start interview", type="primary", disabled=not accepted):
        try:
            with st.spinner("Starting..."):
                call("POST", f"/interview/{token}/start", json={"accept_consent": True})
        except ApiError as error:
            st.error(str(error))
        else:
            st.rerun()


def show_chat(token: str, info: dict) -> None:
    for turn in info["transcript"]:
        with st.chat_message("assistant" if turn["speaker"] == "agent" else "user"):
            st.write(turn["text"])

    with st.sidebar:
        st.subheader("Prefer to talk?")
        st.write("You can continue this interview by voice. It picks up where you are now.")
        st.link_button("Start voice interview", f"{PUBLIC_API_URL}/voice/{token}", type="primary")
        st.caption(
            "Opens a new tab. Click Start and allow the microphone. Use headphones if you can. "
            "When you finish, come back here and refresh to see the conversation."
        )

    pending = st.session_state.get("pending_message")
    message = st.chat_input("Type your answer")
    if message:
        # One ID per message: if it has to be sent again, the API knows it's the same message.
        pending = {"text": message, "id": uuid.uuid4().hex}
        st.session_state["pending_message"] = pending
        send(token, pending)
    elif pending:
        # The last send failed (or we never heard back). Sending it again is safe: same ID.
        if st.button("Send again", type="primary"):
            send(token, pending)
        else:
            with st.chat_message("user"):
                st.write(pending["text"])
            st.warning("This message may not have arrived. Click Send again: it can't be counted twice.")


def send(token: str, pending: dict) -> None:
    with st.chat_message("user"):
        st.write(pending["text"])
    try:
        with st.spinner("..."):
            call(
                "POST",
                f"/interview/{token}/message",
                json={"text": pending["text"], "client_turn_id": pending["id"]},
            )
    except ApiError as error:
        st.error(str(error))
        return  # keep the pending message for "Send again"
    del st.session_state["pending_message"]
    st.rerun()  # reload from the API: the agent's reply, or "finished" after the last one
