"""Streamlit entry point. Run from the project folder:

    .venv\\Scripts\\python -m streamlit run dashboard/app.py

A link with ?token=... opens the candidate interview page only.
Everyone else sees the recruiter pages (after logging in).
"""

import streamlit as st

from navigation import register
from views import analytics, candidates, interview, login, report, screenings

st.set_page_config(page_title="Sahayak", page_icon="🎙️", layout="wide")

interview_page = st.Page(interview.render, title="Interview", url_path="interview")

if st.query_params.get("token"):
    # A candidate: show only the interview, with no recruiter menu.
    page = st.navigation([interview_page], position="hidden")
elif st.session_state.get("token"):
    page = st.navigation(
        [
            register("screenings", st.Page(screenings.render, title="Screenings", url_path="screenings", default=True)),
            register("candidates", st.Page(candidates.render, title="Candidates", url_path="candidates")),
            register("report", st.Page(report.render, title="Report", url_path="report")),
            register("analytics", st.Page(analytics.render, title="Analytics", url_path="analytics")),
        ]
    )
    with st.sidebar:
        st.caption(f"Logged in as {st.session_state.get('email')}")
        if st.button("Log out"):
            st.session_state.clear()
            st.rerun()
else:
    page = st.navigation([st.Page(login.render, title="Log in", url_path="login", default=True)], position="hidden")

page.run()
