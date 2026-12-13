"""The candidate lifecycle: invited -> in_progress -> completed -> scored, or cancelled."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from sahayak.config import Settings
from sahayak.db import session_factory, utcnow
from sahayak.fakes import FakeEmbedder, FakeLLM
from sahayak.interview import prompts
from sahayak.interview.engine import InterviewCancelledError, InterviewEngine
from sahayak.models import Candidate, CandidateStatus, InterviewSession, InvalidStatusChange
from sahayak.scoring.service import score_candidate_in_background
from sahayak.security import hash_link_token, new_link_token
from tests.conftest import create_candidate, register_and_login

ANSWER = "I handled about forty customer calls a day at my last job and solved most issues."


def new_candidate(status: CandidateStatus) -> Candidate:
    return Candidate(name="C", status=status, link_token_hash=hash_link_token(new_link_token()), link_expires_at=utcnow() + timedelta(days=1))


def cancel(client: TestClient, candidate_id: int, headers: dict[str, str]) -> int:
    return client.post(f"/candidates/{candidate_id}/cancel", headers=headers).status_code


def test_status_changes_follow_the_lifecycle() -> None:
    candidate = new_candidate(CandidateStatus.INVITED)
    candidate.move_to(CandidateStatus.IN_PROGRESS)
    candidate.move_to(CandidateStatus.COMPLETED)
    candidate.move_to(CandidateStatus.SCORED)
    candidate.move_to(CandidateStatus.SCORED)  # scoring again is allowed
    assert candidate.cancelled_at is None

    for status in (CandidateStatus.INVITED, CandidateStatus.COMPLETED, CandidateStatus.CANCELLED):
        with pytest.raises(InvalidStatusChange):
            candidate.move_to(status)  # a scored interview can't go back or be cancelled

    cancelled = new_candidate(CandidateStatus.INVITED)
    cancelled.move_to(CandidateStatus.CANCELLED)
    assert cancelled.cancelled_at is not None
    with pytest.raises(InvalidStatusChange):
        cancelled.move_to(CandidateStatus.IN_PROGRESS)  # a cancelled interview can't restart


def test_cancelling_an_unopened_link_disables_it(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, token = create_candidate(client, auth_headers)
    response = client.post(f"/candidates/{candidate_id}/cancel", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["cancelled_at"] is not None

    # The text page, the start button and the voice page all refuse, with a clear message.
    info = client.get(f"/interview/{token}")
    assert info.status_code == 410
    assert info.json()["detail"] == prompts.INTERVIEW_CANCELLED
    assert client.post(f"/interview/{token}/start", json={"accept_consent": True}).status_code == 410
    assert client.post(f"/voice/{token}/session").status_code == 410


def test_cancelling_mid_interview_keeps_the_answers(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    client.post(f"/interview/{token}/message", json={"text": ANSWER})

    assert cancel(client, candidate_id, auth_headers) == 200
    assert client.post(f"/interview/{token}/message", json={"text": ANSWER}).status_code == 410

    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["status"] == "cancelled"
    assert len(report["transcript"]) == 3  # greeting, the answer, the reply: kept for the recruiter
    with session_factory()() as db:
        assert all(session.ended_at is not None for session in db.query(InterviewSession))


def test_only_unfinished_interviews_can_be_cancelled(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, _ = create_candidate(client, auth_headers)
    assert cancel(client, candidate_id, auth_headers) == 200
    assert cancel(client, candidate_id, auth_headers) == 409  # already cancelled

    finished_id, _ = create_candidate(client, auth_headers)
    with session_factory()() as db:
        db.get(Candidate, finished_id).status = CandidateStatus.SCORED
        db.commit()
    assert cancel(client, finished_id, auth_headers) == 409  # finished: there's a report to review instead


def test_only_the_owner_can_cancel(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, token = create_candidate(client, auth_headers)
    other_recruiter = register_and_login(client, "other@example.com")
    assert cancel(client, candidate_id, other_recruiter) == 404
    assert client.get(f"/interview/{token}").status_code == 200  # still works


def test_a_running_voice_call_is_refused_after_cancelling(
    client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    """The voice pipeline calls the engine directly, so the engine checks the status itself."""
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    cancel(client, candidate_id, auth_headers)
    with session_factory()() as db:
        engine = InterviewEngine(db, FakeLLM(), FakeEmbedder(), settings)
        with pytest.raises(InterviewCancelledError):
            engine.handle_message(db.get(Candidate, candidate_id), ANSWER)


def test_a_cancelled_interview_is_never_scored(
    client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    cancel(client, candidate_id, auth_headers)
    llm = FakeLLM()
    score_candidate_in_background(candidate_id, llm, settings)
    assert llm.calls == []
    with session_factory()() as db:
        assert db.get(Candidate, candidate_id).report is None
