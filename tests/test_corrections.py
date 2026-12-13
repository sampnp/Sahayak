"""Recruiters correct scores with a reason; every change is kept as history (D64)."""

from fastapi.testclient import TestClient

from sahayak.db import session_factory
from sahayak.fakes import FakeLLM
from sahayak.models import Report, ScoreCorrection
from tests.conftest import create_candidate
from tests.test_scoring import finish_interview, quoting_judge

REASON = "The answer had no real example of an angry customer."


def scored_candidate(client: TestClient, headers: dict[str, str], fake_llm: FakeLLM) -> int:
    """A finished interview whose AI report gives 4 on every question (suggestion: Advance)."""
    fake_llm.judge = quoting_judge
    candidate_id, token = create_candidate(client, headers)
    finish_interview(client, token)
    return candidate_id


def correct(client: TestClient, candidate_id: int, headers: dict[str, str], **body) -> object:  # type: ignore[no-untyped-def]
    return client.post(f"/candidates/{candidate_id}/corrections", json=body, headers=headers)


def report_of(client: TestClient, candidate_id: int, headers: dict[str, str]) -> dict:
    return client.get(f"/candidates/{candidate_id}/report", headers=headers).json()


def test_a_correction_changes_the_final_score_and_keeps_the_ai_score(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    candidate_id = scored_candidate(client, auth_headers, fake_llm)
    assert report_of(client, candidate_id, auth_headers)["recommendation"] == "Advance"

    response = correct(client, candidate_id, auth_headers, position=1, new_score=1, reason=REASON)
    assert response.status_code == 201
    assert response.json()["old_score"] == 4 and response.json()["recruiter_email"] == "rec@example.com"

    report = report_of(client, candidate_id, auth_headers)
    first = report["scores"][0]
    assert (first["score"], first["ai_score"], first["corrected"]) == (1, 4, True)
    assert report["scores"][1]["corrected"] is False
    # Scores 1, 4, 4, 4, 4: average 3.4, so the same rule as the AI's now says Review.
    assert report["recommendation"] == "Review"
    assert report["ai_recommendation"] == "Advance"
    assert [c["reason"] for c in report["corrections"]] == [REASON]
    candidates = client.get(f"/screenings/{report_screening(client, auth_headers)}/candidates", headers=auth_headers).json()
    assert candidates[0]["recommendation"] == "Review"  # the list shows the final suggestion too


def report_screening(client: TestClient, headers: dict[str, str]) -> int:
    return client.get("/screenings", headers=headers).json()[0]["id"]


def test_a_reason_is_required(client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM) -> None:
    candidate_id = scored_candidate(client, auth_headers, fake_llm)
    for reason in (None, "", "too short", "          spaces          "):
        body = {"position": 1, "new_score": 2} | ({} if reason is None else {"reason": reason})
        assert correct(client, candidate_id, auth_headers, **body).status_code == 422, reason
    assert report_of(client, candidate_id, auth_headers)["corrections"] == []


def test_corrections_that_make_no_sense_are_refused(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    not_finished, _ = create_candidate(client, auth_headers)
    assert correct(client, not_finished, auth_headers, position=1, new_score=2, reason=REASON).status_code == 409

    candidate_id = scored_candidate(client, auth_headers, fake_llm)
    assert correct(client, candidate_id, auth_headers, position=9, new_score=2, reason=REASON).status_code == 422
    assert correct(client, candidate_id, auth_headers, position=1, new_score=4, reason=REASON).status_code == 422  # no change
    assert correct(client, candidate_id, auth_headers, position=1, new_score=6, reason=REASON).status_code == 422


def test_every_change_is_kept_in_the_history(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    candidate_id = scored_candidate(client, auth_headers, fake_llm)
    correct(client, candidate_id, auth_headers, position=2, new_score=2, reason=REASON)
    correct(client, candidate_id, auth_headers, position=2, new_score=3, reason="On second reading, the example was partly specific.")

    report = report_of(client, candidate_id, auth_headers)
    history = [(c["position"], c["old_score"], c["new_score"]) for c in report["corrections"]]
    assert history == [(2, 4, 2), (2, 2, 3)]  # each change starts from the score before it
    assert report["scores"][1]["score"] == 3  # the newest one counts
    assert report["scores"][1]["ai_score"] == 4  # the AI's score is never overwritten


def test_a_corrected_score_counts_as_checked_evidence(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    """An unverified AI score forces Review. Once a person sets the score, it counts as checked."""
    candidate_id = scored_candidate(client, auth_headers, fake_llm)
    with session_factory()() as db:
        report = db.query(Report).one()
        scores = [dict(item) for item in report.question_scores]
        scores[0]["verified"] = False
        report.question_scores = scores
        report.recommendation = "Review"
        db.commit()
    correct(client, candidate_id, auth_headers, position=1, new_score=5, reason="I checked the transcript: a clear, specific example.")
    assert report_of(client, candidate_id, auth_headers)["recommendation"] == "Advance"


def test_rescoring_keeps_the_corrections(client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM) -> None:
    candidate_id = scored_candidate(client, auth_headers, fake_llm)
    correct(client, candidate_id, auth_headers, position=1, new_score=1, reason=REASON)
    assert client.post(f"/candidates/{candidate_id}/rescore", headers=auth_headers).status_code == 202
    report = report_of(client, candidate_id, auth_headers)
    assert report["scores"][0]["score"] == 1  # the person's decision still counts
    assert len(report["corrections"]) == 1


def test_analytics_use_the_final_scores(client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM) -> None:
    candidate_id = scored_candidate(client, auth_headers, fake_llm)
    correct(client, candidate_id, auth_headers, position=1, new_score=1, reason=REASON)
    analytics = client.get(f"/screenings/{report_screening(client, auth_headers)}/analytics", headers=auth_headers).json()
    assert analytics["questions"][0]["average_score"] == 1
    assert analytics["recommendation_counts"]["Review"] == 1


def test_corrections_never_reach_the_candidate_and_are_deleted_with_them(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    fake_llm.judge = quoting_judge
    candidate_id, token = create_candidate(client, auth_headers)
    finish_interview(client, token)
    correct(client, candidate_id, auth_headers, position=1, new_score=1, reason=REASON)
    assert REASON not in client.get(f"/interview/{token}").text

    assert client.delete(f"/candidates/{candidate_id}", headers=auth_headers).status_code == 204
    with session_factory()() as db:
        assert db.query(ScoreCorrection).count() == 0
