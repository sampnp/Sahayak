"""A small page for scoring the answers in evals/human_labels.csv, one at a time.

Run from the project folder (port 8502, so it can run next to the dashboard on 8501):
    .venv\\Scripts\\python -m streamlit run evals/label_app.py --server.port 8502

Every click saves straight into the CSV, so you can stop and come back any time.
The AI's scores are never shown while scoring: the comparison only means something
if the human doesn't know what the AI gave ("blind" labelling).
"""

import streamlit as st

from evals.human_agreement import LABELS_PATH, REPORT_PATH, compare, read_labels, write_labels
from scripts.seed_demo import QUESTIONS

MARKDOWN_CHARACTERS = "\\`*_[]#|<>$~"


def plain(text: str) -> str:
    """Escape Markdown characters, so "$200" isn't shown as a maths formula."""
    for character in MARKDOWN_CHARACTERS:
        text = text.replace(character, "\\" + character)
    return text


def first_unscored(rows: list[dict[str, str]]) -> int:
    return next((index for index, row in enumerate(rows) if not row["human_score"].strip()), 0)


st.set_page_config(page_title="Score answers", page_icon="📝")
st.title("Score the candidate answers")

if not LABELS_PATH.exists():
    st.error("No answers to score yet. First run: .venv\\Scripts\\python -m evals.human_agreement export")
    st.stop()

rows = read_labels(LABELS_PATH)
scored = sum(1 for row in rows if row["human_score"].strip())
if "index" not in st.session_state:
    st.session_state.index = first_unscored(rows)
index = st.session_state.index
row = rows[index]
current = row["human_score"].strip()

st.progress(scored / len(rows), text=f"{scored} of {len(rows)} answers scored")

question_number = int(row["question"])
_, low, mid, high = QUESTIONS[question_number - 1]
st.subheader(f"Answer {index + 1} of {len(rows)}")
st.markdown(f"**Question {question_number}:** {row['question_text']}")

st.markdown("**What the candidate said:**")
with st.container(border=True):
    # The export joins several messages with " / "; show each one as its own paragraph.
    for line in row["candidate_answer"].split(" / "):
        st.markdown(plain(line))

st.markdown("**Rubric for this question** (2 and 4 are in between):")
st.markdown(f"- **1:** {low}\n- **3:** {mid}\n- **5:** {high}")
st.caption("Score what they said, not their grammar. Keywords with no real example or explanation are at most a 3.")

st.markdown("**Your score:**" + (f" currently **{current}**" if current else ""))
for score, column in zip(range(1, 6), st.columns(5)):
    chosen = current == str(score)
    if column.button(str(score), key=f"score_{score}", type="primary" if chosen else "secondary", width="stretch"):
        row["human_score"] = str(score)
        try:
            write_labels(rows, LABELS_PATH)
        except PermissionError:
            # Windows locks a file while Excel has it open.
            st.error("Can't save: human_labels.csv is open in Excel. Close Excel, then click the score again.")
            st.stop()
        # Go to the next answer that still needs a score (or stay on the last one).
        st.session_state.index = min(index + 1, len(rows) - 1)
        st.rerun()

back, forward = st.columns(2)
if back.button("← Previous answer", disabled=index == 0, width="stretch"):
    st.session_state.index = index - 1
    st.rerun()
if forward.button("Next answer →", disabled=index == len(rows) - 1, width="stretch"):
    st.session_state.index = index + 1
    st.rerun()

st.divider()
if scored == len(rows):
    st.success("All answers are scored. Thank you! Now compare them with the AI judge's scores.")
else:
    st.info(f"{len(rows) - scored} answers left. You can stop any time: your scores are already saved.")
# Comparing shows the AI's scores, so it's best done once, after scoring everything.
if st.button("Compare my scores with the AI judge", disabled=scored < 2, type="primary" if scored == len(rows) else "secondary"):
    st.write(compare())
    if REPORT_PATH.exists():
        st.markdown(REPORT_PATH.read_text(encoding="utf-8"))
