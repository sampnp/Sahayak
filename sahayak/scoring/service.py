"""Score a finished interview and save the report. Runs as a background task after the interview."""

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from sahayak import tracing
from sahayak.config import Settings
from sahayak.db import session_factory
from sahayak.llm import LLM
from sahayak.models import Candidate, CandidateStatus, InterviewSession, Report, Turn
from sahayak.scoring.judge import JUDGE_VERSION, QuestionTranscript, judge_interview

logger = logging.getLogger(__name__)


def interview_config(candidate: Candidate) -> dict[str, Any]:
    """The setup this interview ran with: the snapshot saved at its start (D63).

    Interviews from before snapshots existed fall back to the screening as it is now.
    """
    for session in candidate.sessions:
        if session.config_snapshot:
            return session.config_snapshot
    return candidate.screening.snapshot()


def collect_transcript(db: Session, candidate: Candidate) -> list[QuestionTranscript]:
    """Group the candidate's turns by question, ready for the judge."""
    questions = {
        item["position"]: QuestionTranscript(
            item["position"], item["text"], item["rubric_1"], item["rubric_3"], item["rubric_5"]
        )
        for item in interview_config(candidate)["questions"]
    }
    turns = db.scalars(
        select(Turn).join(InterviewSession).where(InterviewSession.candidate_id == candidate.id).order_by(Turn.id)
    )
    for turn in turns:
        if turn.question_position in questions:
            questions[turn.question_position].exchange.append((turn.speaker, turn.text))
    return [questions[position] for position in sorted(questions)]


def score_candidate(db: Session, candidate: Candidate, llm: LLM, settings: Settings) -> Report:
    """Run the judge and store the result. On failure the report says "failed" with the reason."""
    report = candidate.report or Report(candidate=candidate)
    report.status = "pending"
    report.error = None
    report.judge_format_attempts = None  # set again below; a failed re-score must not keep the old value
    db.add(report)
    db.commit()
    try:
        with tracing.span("score_interview", f"candidate-{candidate.id}") as trace:
            config = interview_config(candidate)
            scored = judge_interview(
                llm,
                config["role"],
                config["required_skills"],
                collect_transcript(db, candidate),
                max_tokens=settings.scoring_max_tokens,
            )
            trace.update(output={"recommendation": scored.recommendation, "scores": scored.question_scores})
    except Exception as error:  # rate limit after retries, invalid output twice, network...
        logger.exception("Scoring failed for candidate %s", candidate.id)
        report.status = "failed"
        report.error = f"{type(error).__name__}: {error}"[:500]
        db.commit()
        return report
    report.question_scores = scored.question_scores
    report.summary = scored.summary
    report.recommendation = scored.recommendation
    report.judge_version = JUDGE_VERSION
    report.model = settings.llm_model
    report.judge_format_attempts = scored.format_attempts
    report.status = "ready"
    candidate.move_to(CandidateStatus.SCORED)
    db.commit()
    return report


def score_candidate_in_background(candidate_id: int, llm: LLM, settings: Settings) -> None:
    """Entry point for FastAPI BackgroundTasks: opens its own database session."""
    with session_factory()() as db:
        candidate = db.get(Candidate, candidate_id)
        # Only finished interviews: a voice call that ends because the recruiter cancelled
        # the interview also ends "finished", but there is nothing to score.
        if candidate is not None and candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED):
            score_candidate(db, candidate, llm, settings)
