"""List screenings and create a new one (role, questions with rubric, job description, FAQ)."""

import streamlit as st

from api_client import ApiError, call
from navigation import go_to

LANGUAGE_LABELS = {"english": "English", "bilingual": "Bilingual (Hindi / English / Hinglish)"}


def render() -> None:
    token = st.session_state["token"]
    st.title("Screenings")
    if "flash" in st.session_state:  # a message from the previous run (after creating a screening)
        st.success(st.session_state.pop("flash"))

    try:
        screenings = call("GET", "/screenings", token)
    except ApiError as error:
        st.error(str(error))
        return

    for screening in screenings:
        with st.expander(f"{screening['role']}  ·  {len(screening['questions'])} questions"):
            st.write(f"**Language:** {LANGUAGE_LABELS[screening['language_mode']]}")
            st.write(f"**Required skills:** {', '.join(screening['required_skills']) or '-'}")
            for question in screening["questions"]:
                st.write(f"{question['position']}. {question['text']}")
            if st.button("Manage candidates", key=f"open-{screening['id']}"):
                st.session_state["screening_id"] = screening["id"]
                go_to("candidates")
    if not screenings:
        st.info("No screenings yet. Create your first one below.")

    st.subheader("Create a screening")
    question_count = st.number_input("Number of questions", min_value=5, max_value=8, value=5)
    with st.form("create_screening"):
        role = st.text_input("Role", placeholder="Customer Support Executive")
        skills = st.text_input("Required skills (comma separated)", placeholder="communication, patience")
        language_mode = st.selectbox(
            "Language mode", list(LANGUAGE_LABELS), format_func=lambda key: LANGUAGE_LABELS[key]
        )
        job_description = st.text_area("Job description", height=150)
        company_faq = st.text_area(
            "Company FAQ (salary range, location, timings...)",
            height=150,
            help="The agent answers candidate questions only from the job description and this FAQ.",
        )
        questions = []
        for number in range(1, int(question_count) + 1):
            st.markdown(f"**Question {number}**")
            text = st.text_input("Question", key=f"q{number}")
            low, mid, high = st.columns(3)
            questions.append(
                {
                    "text": text,
                    "rubric_1": low.text_area("A 1 answer looks like...", key=f"r1-{number}", height=80),
                    "rubric_3": mid.text_area("A 3 answer looks like...", key=f"r3-{number}", height=80),
                    "rubric_5": high.text_area("A 5 answer looks like...", key=f"r5-{number}", height=80),
                }
            )
        if st.form_submit_button("Create screening", type="primary"):
            body = {
                "role": role,
                "required_skills": [skill.strip() for skill in skills.split(",") if skill.strip()],
                "language_mode": language_mode,
                "job_description": job_description,
                "company_faq": company_faq,
                "questions": questions,
            }
            try:
                created = call("POST", "/screenings", token, json=body)
            except ApiError as error:
                st.error(str(error))
            else:
                st.session_state["screening_id"] = created["id"]
                st.session_state["flash"] = f"Screening '{created['role']}' created. Now add candidates."
                st.rerun()  # reload so the new screening appears in the list
