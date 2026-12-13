"""Recruiter analytics: numbers across all candidates of one screening."""

from datetime import timedelta

from fastapi.testclient import TestClient

from sahayak.db import session_factory, utcnow
from sahayak.models import Candidate, InterviewSession, Report, Turn
from sahayak.security import hash_link_token, new_link_token
from tests.conftest import register_and_login, screening_payload


def scores(*values: int, verified: bool = True) -> list[dict]:
    return [
        {"position": number, "score": value, "quotes": [], "reason": "", "verified": verified}
        for number, value in enumerate(values, start=1)
    ]


def add_candidate(screening_id: int, status: str, report: Report | None = None,
                  session: InterviewSession | None = None) -> None:
    with session_factory()() as db:
        candidate = Candidate(
            screening_id=screening_id, name="C", status=status,
            link_token_hash=hash_link_token(new_link_token()),
            link_expires_at=utcnow() + timedelta(days=7),
        )
        candidate.report = report
        if session is not None:
            candidate.sessions = [session]
        db.add(candidate)
        db.commit()


def test_empty_screening_has_no_averages(client: TestClient, auth_headers: dict[str, str]) -> None:
    screening = client.post("/screenings", json=screening_payload(), headers=auth_headers).json()
    data = client.get(f"/screenings/{screening['id']}/analytics", headers=auth_headers).json()
    assert data["total_candidates"] == 0
    assert data["completion_rate"] is None
    assert data["lowest_scoring_position"] is None
    assert all(q["average_score"] is None for q in data["questions"])
    assert data["voice_latency_median_ms"] is None


def test_analytics_counts_and_averages(client: TestClient, auth_headers: dict[str, str]) -> None:
    screening = client.post("/screenings", json=screening_payload(), headers=auth_headers).json()
    sid = screening["id"]
    start = utcnow()
    add_candidate(sid, "invited")
    add_candidate(sid, "in_progress")
    add_candidate(
        sid, "scored",
        Report(status="ready", recommendation="Advance", question_scores=scores(5, 4, 3, 5, 5)),
        InterviewSession(state="done", channel="text", started_at=start, ended_at=start + timedelta(minutes=8)),
    )
    add_candidate(
        sid, "scored",
        Report(status="ready", recommendation="Review", question_scores=scores(3, 2, 1, 3, 3, verified=False)),
        InterviewSession(
            state="done", channel="voice", started_at=start, ended_at=start + timedelta(minutes=12),
            turns=[Turn(speaker="agent", text="Hi", latency_total_ms=ms) for ms in (2000, 3000, 4000)],
        ),
    )
    add_candidate(sid, "completed", Report(status="failed"))

    data = client.get(f"/screenings/{sid}/analytics", headers=auth_headers).json()
    assert data["total_candidates"] == 5
    assert data["status_counts"] == {"invited": 1, "in_progress": 1, "completed": 1, "scored": 2, "cancelled": 0}
    assert data["completion_rate"] == 0.75  # 3 finished of 4 started
    assert data["scored_candidates"] == 2 and data["failed_reports"] == 1
    assert data["recommendation_counts"] == {"Advance": 1, "Review": 1, "Not now": 0}

    q1, q2, q3 = data["questions"][:3]
    assert q1["average_score"] == 4.0 and q1["answered"] == 2
    assert q1["score_counts"] == {"1": 0, "2": 0, "3": 1, "4": 0, "5": 1}  # JSON keys are strings
    assert q2["average_score"] == 3.0
    assert q3["unverified"] == 1
    assert data["lowest_scoring_position"] == 3  # average 2.0

    assert data["channel_counts"] == {"text": 1, "voice": 1}
    assert data["median_interview_minutes"] == 10.0
    assert data["voice_turns_measured"] == 3
    assert data["voice_latency_median_ms"] == 3000


def test_analytics_only_for_own_screenings(client: TestClient, auth_headers: dict[str, str]) -> None:
    screening = client.post("/screenings", json=screening_payload(), headers=auth_headers).json()
    other = register_and_login(client, "other@example.com")
    assert client.get(f"/screenings/{screening['id']}/analytics", headers=other).status_code == 404


def test_cancelled_interviews_in_analytics(client: TestClient, auth_headers: dict[str, str]) -> None:
    sid = client.post("/screenings", json=screening_payload(), headers=auth_headers).json()["id"]
    start = utcnow()
    add_candidate(sid, "cancelled")  # cancelled before opening the link: never started
    add_candidate(sid, "cancelled", session=InterviewSession(  # cancelled halfway: started, not finished
        state="question", channel="text", started_at=start, ended_at=start + timedelta(minutes=3)))
    add_candidate(sid, "scored", Report(status="ready", recommendation="Advance", question_scores=scores(4, 4, 4, 4, 4)),
                  InterviewSession(state="done", channel="text", started_at=start, ended_at=start + timedelta(minutes=10)))
    data = client.get(f"/screenings/{sid}/analytics", headers=auth_headers).json()
    assert data["status_counts"]["cancelled"] == 2
    assert data["completion_rate"] == 0.5  # 1 finished of 2 started
    assert data["median_interview_minutes"] == 10  # the cancelled interview's 3 minutes don't count
