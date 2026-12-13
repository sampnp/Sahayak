"""Numbers across all candidates of one screening, for the recruiter's Analytics page.

Everything is computed in Python from the screening's rows, not with SQL GROUP BY queries:
one screening has tens or hundreds of candidates, so this is fast enough, and plain
Python is easier to read and test (see DECISIONS D53).
"""

from statistics import median

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from sahayak.models import CandidateStatus, InterviewSession, Screening, Turn
from sahayak.schemas import QuestionStats, ScreeningAnalytics
from sahayak.scoring.corrections import final_recommendation, final_scores

RECOMMENDATIONS = ["Advance", "Review", "Not now"]
FINISHED = {CandidateStatus.COMPLETED, CandidateStatus.SCORED}


def question_stats(screening: Screening, scored_reports: list[list[dict]]) -> list[QuestionStats]:
    """Average score and score counts (1-5) per question, from the ready reports."""
    stats = []
    for question in screening.questions:
        scores = [
            item for question_scores in scored_reports for item in question_scores
            if item["position"] == question.position
        ]
        values = [item["score"] for item in scores]
        stats.append(
            QuestionStats(
                position=question.position,
                text=question.text,
                answered=len(values),
                average_score=round(sum(values) / len(values), 2) if values else None,
                score_counts={score: values.count(score) for score in range(1, 6)},
                unverified=sum(1 for item in scores if not item["verified"]),
            )
        )
    return stats


def lowest_scoring_position(stats: list[QuestionStats]) -> int | None:
    """The question with the lowest average score: maybe too hard or unclear. Ties: the earlier one."""
    scored = [item for item in stats if item.average_score is not None]
    if not scored:
        return None
    return min(scored, key=lambda item: (item.average_score, item.position)).position


def screening_analytics(db: Session, screening: Screening) -> ScreeningAnalytics:
    candidates = screening.candidates
    status_counts = {status.value: 0 for status in CandidateStatus}
    for candidate in candidates:
        status_counts[candidate.status] += 1
    # Started = left "invited". A candidate cancelled before opening the link never started.
    started = sum(
        1 for c in candidates
        if c.status != CandidateStatus.INVITED and not (c.status == CandidateStatus.CANCELLED and not c.sessions)
    )
    finished = sum(1 for candidate in candidates if candidate.status in FINISHED)

    ready_reports = [c.report for c in candidates if c.report is not None and c.report.status == "ready"]
    recommendation_counts = {name: 0 for name in RECOMMENDATIONS}
    # Final scores and suggestions: the recruiter's corrections count over the AI's (D64).
    for report in ready_reports:
        recommendation = final_recommendation(report)
        if recommendation in recommendation_counts:
            recommendation_counts[recommendation] += 1
    stats = question_stats(screening, [final_scores(report) for report in ready_reports])

    candidate_ids = [candidate.id for candidate in candidates]
    sessions = list(db.scalars(select(InterviewSession).where(InterviewSession.candidate_id.in_(candidate_ids))))
    finished_ids = {candidate.id for candidate in candidates if candidate.status in FINISHED}
    # Only finished interviews: a cancelled one also has an end time, but it's not a full interview.
    minutes = [
        (session.ended_at - session.started_at).total_seconds() / 60
        for session in sessions if session.ended_at is not None and session.candidate_id in finished_ids
    ]
    channel_counts = {"text": 0, "voice": 0}
    for session in sessions:
        channel_counts[session.channel] = channel_counts.get(session.channel, 0) + 1

    latencies = list(
        db.scalars(
            select(Turn.latency_total_ms)
            .join(InterviewSession)
            .where(InterviewSession.candidate_id.in_(candidate_ids), Turn.latency_total_ms.is_not(None))
        )
    )

    return ScreeningAnalytics(
        screening_id=screening.id,
        role=screening.role,
        total_candidates=len(candidates),
        status_counts=status_counts,
        completion_rate=round(finished / started, 3) if started else None,
        scored_candidates=len(ready_reports),
        failed_reports=sum(1 for c in candidates if c.report is not None and c.report.status == "failed"),
        recommendation_counts=recommendation_counts,
        questions=stats,
        lowest_scoring_position=lowest_scoring_position(stats),
        channel_counts=channel_counts,
        median_interview_minutes=round(median(minutes), 1) if minutes else None,
        voice_turns_measured=len(latencies),
        voice_latency_median_ms=round(float(np.median(latencies))) if latencies else None,
        voice_latency_p95_ms=round(float(np.percentile(latencies, 95))) if latencies else None,
    )
