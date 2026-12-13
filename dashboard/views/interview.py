"""The candidate's page: consent notice first, then the text chat."""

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

    message = st.chat_input("Type your answer")
    if message:
        with st.chat_message("user"):
            st.write(message)
        try:
            with st.spinner("..."):
                call("POST", f"/interview/{token}/message", json={"text": message})
        except ApiError as error:
            st.error(str(error))
            return
        st.rerun()  # reload from the API: the agent's reply, or "finished" after the last one
