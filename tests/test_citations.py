"""The similarity threshold and source citations for role answers (D66)."""

from fastapi.testclient import TestClient

from sahayak.config import Settings
from sahayak.fakes import FakeLLM
from sahayak.interview import prompts
from tests.conftest import create_candidate


def start(client: TestClient, token: str) -> None:
    assert client.post(f"/interview/{token}/start", json={"accept_consent": True}).status_code == 200


def say(client: TestClient, token: str, text: str) -> str:
    response = client.post(f"/interview/{token}/message", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()["reply"]


def agent_turns(client: TestClient, headers: dict[str, str], candidate_id: int) -> list[dict]:
    report = client.get(f"/candidates/{candidate_id}/report", headers=headers).json()
    return [turn for turn in report["transcript"] if turn["speaker"] == "agent"]


def test_answer_saves_its_sources_for_the_recruiter(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    candidate_id, token = create_candidate(client, auth_headers)
    start(client, token)
    reply = say(client, token, "What is the salary range for this job?")
    assert "3 to 4 lakh" in reply
    assert any(call["name"] == "reply" for call in fake_llm.calls)  # the LLM wrote the answer

    answer = agent_turns(client, auth_headers, candidate_id)[-1]
    sources = answer["sources"]
    assert sources["used"] is True
    assert sources["chunks"][0]["source"] == "faq"
    assert "Salary range" in sources["chunks"][0]["text"]
    similarities = [chunk["similarity"] for chunk in sources["chunks"]]
    assert similarities == sorted(similarities, reverse=True)  # most similar first
    # Other agent turns (the questions) have no sources.
    assert agent_turns(client, auth_headers, candidate_id)[0]["sources"] is None


def test_question_far_from_the_jd_and_faq_gets_the_fixed_reply_without_an_llm_call(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM, settings: Settings
) -> None:
    settings.retrieval_min_similarity = 0.99  # nothing in the fake JD/FAQ is this close
    candidate_id, token = create_candidate(client, auth_headers)
    start(client, token)
    reply = say(client, token, "What is the salary range for this job?")
    assert reply.startswith(prompts.RECRUITER_WILL_FOLLOW_UP)
    assert not any(call["name"] == "reply" for call in fake_llm.calls)  # no LLM call to guess with

    sources = agent_turns(client, auth_headers, candidate_id)[-1]["sources"]
    assert sources["used"] is False
    assert sources["min_similarity"] == 0.99
    assert sources["chunks"]  # still saved, so the recruiter can see how close the best match was


def test_sources_never_reach_the_candidate(client: TestClient, auth_headers: dict[str, str]) -> None:
    _, token = create_candidate(client, auth_headers)
    start(client, token)
    reply = say(client, token, "What is the salary range for this job?")
    assert "similarity" not in reply
    info = client.get(f"/interview/{token}").json()
    assert all("sources" not in turn for turn in info["transcript"])
