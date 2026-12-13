"""A candidate's report: summary, scores with quotes, transcript, recording, delete."""

import streamlit as st

from api_client import ApiError, call
from navigation import go_to

RECOMMENDATION_COLORS = {"Advance": "green", "Review": "orange", "Not now": "gray"}


def render() -> None:
    token = st.session_state["token"]
    st.title("Report")
    candidate_id = st.session_state.get("candidate_id")
    if candidate_id is None:
        st.info("Open a report from the Candidates page.")
        return
    try:
        report = call("GET", f"/candidates/{candidate_id}/report", token)
    except ApiError as error:
        st.error(str(error))
        return

    st.subheader(f"{report['candidate_name']} · {report['role']}")
    show_recording(candidate_id, report, token)
    show_report(report, token)
    show_transcript(report)
    show_delete(candidate_id, report["candidate_name"], token)


def show_recording(candidate_id: int, report: dict, token: str) -> None:
    """Audio player at the top of the report (voice interviews only)."""
    if not report["has_recording"]:
        st.caption("No recording: this interview was done by text chat.")
        return
    st.markdown("**🎧 Interview recording**")
    try:
        st.audio(call("GET", f"/candidates/{candidate_id}/recording", token), format="audio/wav")
    except ApiError as error:
        st.error(str(error))


def show_report(report: dict, token: str) -> None:
    status = report["report_status"]
    if status is None:
        st.info("The interview hasn't finished yet.")
        return
    if status == "pending":
        st.info("The interview is being scored. Refresh in a few seconds.")
        st.button("Refresh")
        return
    if status == "failed":
        st.error("Scoring failed (for example because of a rate limit).")
        if st.button("Score again"):
            try:
                call("POST", f"/candidates/{report['candidate_id']}/rescore", token)
            except ApiError as error:
                st.error(str(error))
            else:
                st.rerun()
        return

    recommendation = report["recommendation"]
    st.badge(f"Suggestion: {recommendation}", color=RECOMMENDATION_COLORS.get(recommendation, "blue"))
    if report["ai_recommendation"] != recommendation:
        st.caption(f"With your corrections. The AI's scores alone suggested: {report['ai_recommendation']}.")
    st.caption("This is a suggestion based on the scores. You make the final decision.")
    st.write(report["summary"])
    if report.get("judge_version"):
        st.caption(
            f"Interview: {report['prompt_version'] or 'unknown'} prompts, {report['interview_model'] or 'unknown'} · "
            f"Scoring: {report['judge_version']}, {report['judge_model']}"
        )

    st.subheader("Scores")
    for item in report["scores"]:
        with st.container(border=True):
            st.markdown(f"**Q{item['position']}. {item['question']}**")
            score_column, reason_column = st.columns([1, 5])
            if item["corrected"]:
                score_column.metric("Your score", f"{item['score']} / 5")
                score_column.caption(f"AI gave {item['ai_score']} / 5")
            else:
                score_column.metric("Score", f"{item['score']} / 5")
            reason_column.write(item["reason"])
            if not item["verified"]:
                reason_column.badge("Unverified: some evidence was not found in the transcript", color="red")
            for quote in item["quotes"]:
                reason_column.markdown(f"> “{quote}”")
            show_correction_form(report["candidate_id"], item, token)
    show_correction_history(report)


def show_correction_form(candidate_id: int, item: dict, token: str) -> None:
    """Change one score. The reason is required and kept in the history (D64)."""
    with st.expander("Correct this score"):
        with st.form(f"correct-{item['position']}", clear_on_submit=True):
            new_score = st.radio("New score", [1, 2, 3, 4, 5], index=item["score"] - 1, horizontal=True)
            reason = st.text_area("Reason (required, at least 10 characters)", max_chars=1000)
            if st.form_submit_button("Save correction"):
                try:
                    call(
                        "POST",
                        f"/candidates/{candidate_id}/corrections",
                        token,
                        json={"position": item["position"], "new_score": new_score, "reason": reason},
                    )
                except ApiError as error:
                    st.error(str(error))
                else:
                    st.rerun()


def show_correction_history(report: dict) -> None:
    if not report["corrections"]:
        return
    st.subheader("Correction history")
    st.caption("Every change is kept: it can't be edited or removed (only deleting the candidate removes it).")
    for correction in reversed(report["corrections"]):  # newest first
        who = correction["recruiter_email"] or "a deleted account"
        st.markdown(
            f"**Q{correction['position']}: {correction['old_score']} → {correction['new_score']}** "
            f"by {who}, {correction['created_at'][:16].replace('T', ' ')} UTC"
        )
        st.caption(correction["reason"])


def show_transcript(report: dict) -> None:
    st.subheader("Transcript")
    if not report["transcript"]:
        st.caption("No messages yet.")
    for turn in report["transcript"]:
        role = "assistant" if turn["speaker"] == "agent" else "user"
        with st.chat_message(role):
            st.write(turn["text"])
            if turn.get("sources"):
                show_sources(turn["sources"])


SOURCE_NAMES = {"job_description": "Job description", "faq": "FAQ"}


def show_sources(sources: dict) -> None:
    """Where an answer to a role question came from (D66). The candidate never sees this."""
    chunks = sources["chunks"]
    if not sources["used"]:
        best = f"{chunks[0]['similarity']:.2f}" if chunks else "none"
        st.caption(
            f"No JD/FAQ text was close enough to this question (best match {best}, needs "
            f"{sources['min_similarity']:.2f}), so the agent didn't answer and said a recruiter will follow up."
        )
        return
    with st.expander(f"Sources: {len(chunks)} JD/FAQ pieces given to the AI"):
        for chunk in chunks:
            name = SOURCE_NAMES.get(chunk["source"], chunk["source"])
            st.caption(f"{name} · similarity {chunk['similarity']:.2f}")
            st.write(chunk["text"])


def show_delete(candidate_id: int, name: str, token: str) -> None:
    st.subheader("Delete data")
    confirm = st.checkbox(f"I want to permanently delete all data for {name} (transcript, recording, report).")
    if st.button("Delete candidate", type="primary", disabled=not confirm):
        try:
            call("DELETE", f"/candidates/{candidate_id}", token)
        except ApiError as error:
            st.error(str(error))
        else:
            st.session_state.pop("candidate_id", None)
            go_to("candidates")
