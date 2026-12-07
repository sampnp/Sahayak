"""Recruiter login (and sign-up)."""

import streamlit as st

from api_client import ApiError, call


def render() -> None:
    st.title("Sahayak")
    st.caption("AI first-round screening. The recruiter always makes the final decision.")
    log_in_tab, sign_up_tab = st.tabs(["Log in", "Create account"])

    with log_in_tab, st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Log in", type="primary"):
            try:
                result = call("POST", "/auth/login", json={"email": email, "password": password})
            except ApiError as error:
                st.error(str(error))
            else:
                st.session_state["token"] = result["access_token"]
                st.session_state["email"] = email.lower()
                st.rerun()

    with sign_up_tab, st.form("register"):
        new_email = st.text_input("Email", key="new_email")
        new_password = st.text_input("Password (at least 8 characters)", type="password", key="new_password")
        if st.form_submit_button("Create account"):
            try:
                call("POST", "/auth/register", json={"email": new_email, "password": new_password})
            except ApiError as error:
                st.error(str(error))
            else:
                st.success("Account created. You can log in now.")
