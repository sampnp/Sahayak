"""Numbers across all candidates of one screening: who finished, what the AI suggested,
which questions candidates find hardest, and how long interviews and voice replies take."""

import altair as alt
import pandas as pd
import streamlit as st

from api_client import ApiError, call
from views.candidates import STATUS_LABELS, choose_screening

BAR_COLOR = "#257de0"  # one series, so one color (blue reads well on light and dark backgrounds)


def text_color() -> str:
    """Chart text in the page's text color: Altair's default black would vanish in dark mode."""
    return "#efefef" if st.context.theme.type == "dark" else "#191919"


def render() -> None:
    token = st.session_state["token"]
    st.title("Analytics")
    try:
        screening = choose_screening(token)
        if screening is None:
            return
        data = call("GET", f"/screenings/{screening['id']}/analytics", token)
    except ApiError as error:
        st.error(str(error))
        return
    if data["total_candidates"] == 0:
        st.info("No candidates yet. Add some on the Candidates page.")
        return

    show_overview(data)
    show_recommendations(data)
    show_funnel(data)
    show_questions(data)


def show_overview(data: dict) -> None:
    rate = data["completion_rate"]
    minutes = data["median_interview_minutes"]
    latency = data["voice_latency_median_ms"]
    columns = st.columns(5)
    columns[0].metric("Candidates", data["total_candidates"])
    columns[1].metric("Finished", "-" if rate is None else f"{rate:.0%}", help="Finished interviews out of those started")
    columns[2].metric("Reports ready", data["scored_candidates"])
    columns[3].metric("Median interview", "-" if minutes is None else f"{minutes:.0f} min")
    p95 = data["voice_latency_p95_ms"]
    columns[4].metric(
        "Voice reply time",
        seconds(latency),
        help="Median time from the candidate stopping speaking to the agent's first audio "
        f"({data['voice_turns_measured']} replies measured; 95% of replies within {seconds(p95)})",
    )
    channels = data["channel_counts"]
    st.caption(f"Interviews by text: {channels.get('text', 0)} · by voice: {channels.get('voice', 0)}")
    if data["failed_reports"]:
        st.warning(f"{data['failed_reports']} report(s) failed to score. Open them and click 'Score again'.")


def seconds(milliseconds: int | None) -> str:
    return "-" if milliseconds is None else f"{milliseconds / 1000:.1f} s"


def show_recommendations(data: dict) -> None:
    st.subheader("AI suggestions")
    counts = data["recommendation_counts"]
    total = sum(counts.values())
    columns = st.columns(len(counts))
    for column, (name, count) in zip(columns, counts.items()):
        share = f"{count / total:.0%} of scored" if total else None
        column.metric(name, count, delta=share, delta_color="off", delta_arrow="off")
    st.caption("Suggestions only: you make every decision.")


def show_funnel(data: dict) -> None:
    st.subheader("Where candidates are")
    funnel = pd.DataFrame(
        {
            "Status": list(STATUS_LABELS.values()),
            "Candidates": [data["status_counts"][key] for key in STATUS_LABELS],
        }
    )
    st.altair_chart(horizontal_bars(funnel, "Status", "Candidates", ["Status", "Candidates"]), width="stretch")


def show_questions(data: dict) -> None:
    st.subheader("Average score per question")
    questions = pd.DataFrame(data["questions"])
    questions["Question"] = "Q" + questions["position"].astype(str)
    scored = questions.dropna(subset=["average_score"])
    if scored.empty:
        st.caption("No scored reports yet.")
        return
    lowest = data["lowest_scoring_position"]
    lowest_row = questions[questions["position"] == lowest].iloc[0]
    st.write(
        f"Lowest average: **Q{lowest}** ({lowest_row['average_score']:.2f} / 5). "
        "If most candidates score low here, the question may be hard or unclear."
    )
    chart = horizontal_bars(
        scored.rename(columns={"average_score": "Average score", "text": "Full question"}),
        "Question", "Average score", ["Question", "Full question", "Average score", "answered"],
        x_max=5,
    )
    st.altair_chart(chart, width="stretch")

    # The same numbers as a table, with how many 1s ... 5s each question got.
    table = pd.DataFrame(
        {
            "Q": questions["Question"],
            "Question": questions["text"],
            "Scored": questions["answered"],
            "Average": questions["average_score"],
            **{str(score): [row[str(score)] for row in questions["score_counts"]] for score in range(1, 6)},
            "Unverified": questions["unverified"],
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "Question": st.column_config.TextColumn(width="medium"),
            "Average": st.column_config.NumberColumn(format="%.2f"),
            "Unverified": st.column_config.NumberColumn(help="Scores whose quotes were not found in the transcript"),
        },
    )
    st.caption("Columns 1-5: how many candidates got each score.")


def horizontal_bars(frame: pd.DataFrame, label: str, value: str, tooltip: list[str], x_max: float | None = None) -> alt.Chart:
    """One-color bar chart, one bar per row in the given order, with a hover tooltip and the value at the end."""
    is_score = x_max is not None
    axis = alt.Axis(format=".0f", tickMinStep=1)  # whole numbers on the axis: counts and 1-5 scores
    base = alt.Chart(frame).encode(
        y=alt.Y(f"{label}:N", sort=None, title=None, axis=alt.Axis(labelLimit=200)),
        x=alt.X(f"{value}:Q", scale=alt.Scale(domain=[0, x_max]) if is_score else alt.Undefined, axis=axis, title=value),
    )
    bars = base.mark_bar(color=BAR_COLOR, cornerRadiusEnd=4, height=18).encode(tooltip=tooltip)
    labels = base.mark_text(align="left", dx=4, color=text_color()).encode(text=alt.Text(f"{value}:Q", format=".2f" if is_score else "d"))
    # A fixed height per bar, so labels never overlap however many rows there are.
    return (bars + labels).properties(height=alt.Step(32))
