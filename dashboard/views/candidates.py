"""Add candidates, copy their links, cancel interviews, and see everyone's status and recommendation."""

import streamlit as st

from api_client import ApiError, call
from navigation import go_to

STATUS_LABELS = {
    "invited": "Invited",
    "in_progress": "In progress",
    "completed": "Completed (scoring)",
    "scored": "Report ready",
    "cancelled": "Cancelled",
}
ACTIVE = {"invited", "in_progress"}  # the link still works: it can be replaced or cancelled


def choose_screening(token: str) -> dict | None:
    """A screening picker that remembers the last choice."""
    screenings = call("GET", "/screenings", token)
    if not screenings:
        st.info("Create a screening first.")
        return None
    ids = [screening["id"] for screening in screenings]
    remembered = st.session_state.get("screening_id")
    chosen_id = st.selectbox(
        "Screening",
        ids,
        index=ids.index(remembered) if remembered in ids else 0,
        format_func=lambda screening_id: next(s["role"] for s in screenings if s["id"] == screening_id),
    )
    st.session_state["screening_id"] = chosen_id
    return next(screening for screening in screenings if screening["id"] == chosen_id)


def render() -> None:
    token = st.session_state["token"]
    st.title("Candidates")
    try:
        screening = choose_screening(token)
        if screening is None:
            return
        candidates = call("GET", f"/screenings/{screening['id']}/candidates", token)
    except ApiError as error:
        st.error(str(error))
        return

    with st.form("add_candidate", clear_on_submit=True):
        st.subheader("Add a candidate")
        name_column, email_column = st.columns(2)
        name = name_column.text_input("Name")
        email = email_column.text_input("Email (optional)")
        if st.form_submit_button("Add and create link", type="primary"):
            try:
                created = call(
                    "POST",
                    f"/screenings/{screening['id']}/candidates",
                    token,
                    json={"name": name, "email": email or None},
                )
            except ApiError as error:
                st.error(str(error))
            else:
                st.session_state["new_link"] = (created["name"], created["link"])
                st.rerun()

    if "new_link" in st.session_state:
        new_name, new_link = st.session_state["new_link"]
        st.success(f"Link for {new_name} (use the copy icon and send it to the candidate):")
        st.code(new_link, language=None)
        st.caption("Copy it now: for security, Sahayak stores only a fingerprint (hash) of the link and can't show it again.")

    st.subheader(f"{len(candidates)} candidate(s)")
    st.caption("Recommendations are suggestions only. You make the final decision.")
    for candidate in candidates:
        with st.container(border=True):
            info, status, action = st.columns([3, 2, 1])
            info.markdown(f"**{candidate['name']}**  \n{candidate['email'] or ''}")
            status.write(STATUS_LABELS.get(candidate["status"], candidate["status"]))
            if candidate["recommendation"]:
                status.write(f"Suggestion: **{candidate['recommendation']}**")
            if candidate["has_recording"]:
                status.caption("🎧 Voice recording available")
            if action.button("Report", key=f"report-{candidate['id']}"):
                st.session_state["candidate_id"] = candidate["id"]
                go_to("report")
            if candidate["status"] == "cancelled":
                status.caption(f"Cancelled on {candidate['cancelled_at'][:10]}")
                continue  # the link no longer works, so don't show it
            if candidate["status"] not in ACTIVE:
                continue  # finished: the report is what matters now
            with st.expander("Interview link"):
                st.caption(f"Expires {candidate['link_expires_at'][:10]}")
                st.write("Links are shown only once, when they are made. If the candidate lost theirs, make a new one: the old link stops working, and an interview in progress continues where it was.")
                if st.button("Make a new link", key=f"new-link-{candidate['id']}"):
                    try:
                        created = call("POST", f"/candidates/{candidate['id']}/new-link", token)
                    except ApiError as error:
                        st.error(str(error))
                    else:
                        st.session_state["new_link"] = (created["name"], created["link"])
                        st.rerun()
            # Inside an expander, so cancelling takes two clicks and can't happen by accident.
            with st.expander("Cancel this interview"):
                st.write("The candidate's link stops working at once. Answers so far are kept.")
                if st.button("Cancel interview", key=f"cancel-{candidate['id']}"):
                    try:
                        call("POST", f"/candidates/{candidate['id']}/cancel", token)
                    except ApiError as error:
                        st.error(str(error))
                    else:
                        st.rerun()
