"""Each interview keeps the setup it ran with, and each report says which judge wrote it (D63)."""

from fastapi.testclient import TestClient

from sahayak.config import Settings
from sahayak.db import session_factory
from sahayak.fakes import FakeLLM
from sahayak.interview.prompts import PROMPT_VERSION
from sahayak.models import Candidate, InterviewSession, Question, Screening
from sahayak.scoring.judge import JUDGE_VERSION
from tests.conftest import create_candidate
from tests.test_scoring import finish_interview, quoting_judge


def test_starting_saves_the_setup_and_versions(
    client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    with session_factory()() as db:
        session = db.query(InterviewSession).one()
        snapshot = session.config_snapshot
        assert session.prompt_version == PROMPT_VERSION
        assert session.model == settings.llm_model
    assert snapshot["role"] == "Customer Support Executive"
    assert "3 to 4 lakh" in snapshot["company_faq"]
    assert len(snapshot["questions"]) == 5
    assert snapshot["questions"][0]["rubric_5"] == "A specific example with actions and result."


def test_changing_the_screening_later_does_not_change_the_result(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    """Screenings can't be edited in the app today, so the change is made directly in the database:
    scoring (and re-scoring) must still use the questions and rubric the candidate was actually asked."""
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    with session_factory()() as db:
        question = db.query(Question).filter(Question.position == 1).one()
        question.text = "A DIFFERENT QUESTION"
        question.rubric_5 = "A DIFFERENT RUBRIC"
        db.get(Screening, question.screening_id).role = "A DIFFERENT ROLE"
        db.commit()

    fake_llm.judge = quoting_judge
    for _ in range(5):
        client.post(f"/interview/{token}/message", json={"text": "I handled about forty customer calls a day at my last job."})
    client.post(f"/interview/{token}/message", json={"text": "No, that's all, thank you."})

    judge_prompt = " ".join(str(m["content"]) for call in fake_llm.calls if call["name"] == "score" for m in call["messages"])
    assert "Question number 1" in judge_prompt and "A specific example with actions and result." in judge_prompt
    assert "A DIFFERENT" not in judge_prompt
    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["scores"][0]["question"].startswith("Question number 1")


def test_the_report_says_which_prompts_and_models_were_used(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM, settings: Settings
) -> None:
    fake_llm.judge = quoting_judge
    candidate_id, token = create_candidate(client, auth_headers)
    finish_interview(client, token)
    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["prompt_version"] == PROMPT_VERSION
    assert report["judge_version"] == JUDGE_VERSION
    assert report["interview_model"] == report["judge_model"] == settings.llm_model


def test_interviews_from_before_snapshots_still_score(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    fake_llm.judge = quoting_judge
    candidate_id, token = create_candidate(client, auth_headers)
    finish_interview(client, token)
    with session_factory()() as db:  # make it look like an old interview
        session = db.query(InterviewSession).one()
        session.config_snapshot = session.prompt_version = session.model = None
        db.commit()
        assert db.get(Candidate, candidate_id) is not None
    assert client.post(f"/candidates/{candidate_id}/rescore", headers=auth_headers).status_code == 202
    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["report_status"] == "ready"  # uses the screening as it is now
    assert report["prompt_version"] is None  # unknown, and shown as unknown
