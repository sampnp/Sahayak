"""Recruiter corrections on top of the AI's scores (D64).

The AI's scores are never changed. The final score of a question is the newest correction,
or the AI's score if there is none. The recommendation is worked out again from the final
scores with the same rule as the AI's (judge.recommend), so the two can be compared.
"""

from typing import Any

from sahayak.models import Report, ScoreCorrection
from sahayak.scoring.judge import recommend


def latest_corrections(report: Report) -> dict[int, ScoreCorrection]:
    """The newest correction for each corrected question."""
    latest: dict[int, ScoreCorrection] = {}
    for correction in report.corrections:  # oldest first, so newer ones replace older ones
        latest[correction.position] = correction
    return latest


def final_scores(report: Report) -> list[dict[str, Any]]:
    """The AI's score entries with the recruiter's corrections applied.

    Each entry gains "ai_score" and "corrected". A corrected score counts as verified:
    a person has checked it against the transcript.
    """
    latest = latest_corrections(report)
    entries = []
    for item in report.question_scores:
        correction = latest.get(item["position"])
        entry = {**item, "ai_score": item["score"], "corrected": correction is not None}
        if correction is not None:
            entry["score"] = correction.new_score
            entry["verified"] = True
        entries.append(entry)
    return entries


def final_recommendation(report: Report) -> str | None:
    """The suggestion from the final scores. Without corrections it equals the AI's."""
    if not report.corrections:
        return report.recommendation
    entries = final_scores(report)
    return recommend([entry["score"] for entry in entries], all(entry["verified"] for entry in entries))
