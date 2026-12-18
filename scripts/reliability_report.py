r"""Print the reliability metrics of the real interviews in the app database (D77).

Run: .venv\Scripts\python -m scripts.reliability_report

1. Question repetition: of all the questions the agent asked (main questions and follow-ups), how
   many repeated one it had already asked, without the candidate asking for a repeat.
2. Premature interruption (voice only): of the answers measured, how many the agent ended too
   early, so the candidate kept talking (D73), and in how many the candidate heard the agent
   start talking over them. Measured from D77 on: older calls have no numbers.
3. Judge output validity: how often the judge's report was valid JSON on the first try, only
   after its one retry, or not at all. Counted from D77 on.

Only totals are printed: no names and no transcripts. The same repetition and judge numbers for
the simulated interviews are in evals/results/conversation_eval.md and rag_eval.md.
"""

import argparse

from sqlalchemy import select

from sahayak.db import current_database_url, session_factory
from sahayak.migrate import upgrade_database
from sahayak.models import InterviewSession, Report, Turn
from sahayak.reliability import Repetition, interruptions, output_validity, ratio, repetition


def question_texts(session: InterviewSession) -> list[str]:
    """The questions this interview ran with: the snapshot saved at its start (D63), else the screening now."""
    if session.config_snapshot:
        return [question["text"] for question in session.config_snapshot["questions"]]
    return [question.text for question in session.candidate.screening.questions]


def reliability_table() -> str:
    with session_factory()() as db:
        sessions = db.scalars(select(InterviewSession)).all()
        if not sessions:
            return "No interviews yet. Do an interview first."
        total = Repetition()
        asked_three_times = 0
        for session in sessions:
            turns = [
                {"speaker": t.speaker, "text": t.text, "question_position": t.question_position, "action": t.action}
                for t in session.turns
            ]
            result = repetition(turns, question_texts(session))
            total = total.add(result)
            if result.most_times >= 3:
                asked_three_times += 1
        cut = interruptions(
            db.execute(select(Turn.cut_offs, Turn.cut_offs_heard).where(Turn.speaker == "candidate")).all()
        )
        validity = output_validity(
            db.execute(select(Report.status, Report.judge_format_attempts, Report.error)).all()
        )
        voice = sum(session.channel == "voice" for session in sessions)

    lines = [
        "| Metric | Value |",
        "|---|---|",
        f"| Interviews | {len(sessions)} ({voice} voice, {len(sessions) - voice} text) |",
        f"| Questions asked again without the candidate asking | {ratio(total.repeated, total.asked)} |",
        f"| Interviews where one question was asked 3 or more times | {asked_three_times} |",
        f"| Voice answers measured for interruptions (since D77) | {cut.answers} |",
        f"| Answers the agent ended too early (the candidate kept talking) | {ratio(cut.cut_off, cut.answers)} |",
        f"| ...and the candidate heard the agent start talking over them | {ratio(cut.heard, cut.answers)} |",
        f"| Judge reports: valid JSON on the first try (since D77) | {ratio(validity.first_try, validity.total)} |",
        f"| Judge reports: valid only after the retry | {ratio(validity.after_retry, validity.total)} |",
        f"| Judge reports: no valid report (scoring failed) | {ratio(validity.failed, validity.total)} |",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    upgrade_database(current_database_url())
    print(reliability_table())
