"""Data isolation: a recruiter sees only their own data, and a candidate sees only their own role.

Two kinds of leaks are tested:
- cross-recruiter: every recruiter endpoint that takes a screening or candidate id refuses
  another recruiter's ids (404, so they can't even learn that the id exists);
- cross-role: a candidate's questions are answered only from their own screening's job
  description and FAQ, even when another role says something different.
"""

from fastapi.testclient import TestClient

from sahayak.api.main import app
from sahayak.db import session_factory
from sahayak.fakes import FakeEmbedder, FakeLLM
from sahayak.models import Candidate, Screening
from sahayak.retrieval import index_screening, search
from tests.conftest import register_and_login, screening_payload

# Every recruiter endpoint with a screening or candidate id in its path.
# test_every_id_endpoint_is_covered fails if a new one is added without being listed here.
ID_ENDPOINTS = [
    ("GET", "/screenings/{screening_id}"),
    ("GET", "/screenings/{screening_id}/analytics"),
    ("GET", "/screenings/{screening_id}/candidates"),
    ("POST", "/screenings/{screening_id}/candidates"),
    ("GET", "/candidates/{candidate_id}"),
    ("GET", "/candidates/{candidate_id}/report"),
    ("POST", "/candidates/{candidate_id}/corrections"),
    ("GET", "/candidates/{candidate_id}/recording"),
    ("POST", "/candidates/{candidate_id}/rescore"),
    ("POST", "/candidates/{candidate_id}/cancel"),
    ("POST", "/candidates/{candidate_id}/new-link"),
    ("DELETE", "/candidates/{candidate_id}"),
]
# Valid request bodies, so the test checks ownership and not input validation.
BODIES = {
    "/screenings/{screening_id}/candidates": {"name": "X"},
    "/candidates/{candidate_id}/corrections": {"position": 1, "new_score": 3, "reason": "Checking isolation here"},
}


def analyst_payload() -> dict:
    """A second role whose facts conflict with the first one's (salary 3-4 lakh in Pune)."""
    payload = screening_payload()
    payload["role"] = "Data Analyst"
    payload["job_description"] = "Analyse sales data and build weekly reports in spreadsheets."
    payload["company_faq"] = "Salary range is 9 to 12 lakh per year. Office is in Bengaluru."
    return payload


def setup_recruiter(client: TestClient, email: str, payload: dict | None = None) -> tuple[dict, int, int, str]:
    """A recruiter with one screening and one candidate. Returns (headers, screening id, candidate id, token)."""
    headers = register_and_login(client, email)
    screening = client.post("/screenings", json=payload or screening_payload(), headers=headers).json()
    candidate = client.post(f"/screenings/{screening['id']}/candidates", json={"name": "Asha"}, headers=headers).json()
    return headers, screening["id"], candidate["id"], candidate["link"].split("token=")[1]


def test_every_id_endpoint_is_covered() -> None:
    # The OpenAPI description (what /docs shows) lists every endpoint with its methods.
    routes = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        if "{screening_id}" in path or "{candidate_id}" in path
        for method in methods
    }
    assert routes == set(ID_ENDPOINTS)


def test_another_recruiter_gets_404_everywhere(client: TestClient) -> None:
    _, screening_id, candidate_id, token = setup_recruiter(client, "owner@example.com")
    other, _, _, _ = setup_recruiter(client, "other@example.com")

    for method, path in ID_ENDPOINTS:
        url = path.format(screening_id=screening_id, candidate_id=candidate_id)
        response = client.request(method, url, headers=other, json=BODIES.get(path))
        assert response.status_code == 404, (method, path, response.status_code)

    # Nothing changed for the owner: the candidate still exists, isn't cancelled, and the link still works.
    with session_factory()() as db:
        candidate = db.get(Candidate, candidate_id)
        assert candidate is not None and candidate.status == "invited"
    assert client.get(f"/interview/{token}").status_code == 200
    assert [s["role"] for s in client.get("/screenings", headers=other).json()] == ["Customer Support Executive"]


def test_recruiter_endpoints_need_a_recruiter_login(client: TestClient) -> None:
    """A candidate's link token is not a login: it can't be used on recruiter endpoints."""
    _, screening_id, candidate_id, token = setup_recruiter(client, "owner@example.com")
    for headers in ({}, {"Authorization": f"Bearer {token}"}, {"Authorization": "Bearer not-a-jwt"}):
        for method, path in ID_ENDPOINTS:
            url = path.format(screening_id=screening_id, candidate_id=candidate_id)
            assert client.request(method, url, headers=headers, json=BODIES.get(path)).status_code == 401, (method, path)


def test_a_candidate_gets_facts_only_from_their_own_role(client: TestClient, fake_llm: FakeLLM) -> None:
    _, _, _, support_token = setup_recruiter(client, "owner@example.com")
    _, _, _, analyst_token = setup_recruiter(client, "other@example.com", analyst_payload())

    def ask(token: str, question: str) -> tuple[str, str]:
        client.post(f"/interview/{token}/start", json={"accept_consent": True})
        before = len(fake_llm.calls)
        reply = client.post(f"/interview/{token}/message", json={"text": question}).json()["reply"]
        prompts_sent = " ".join(str(m["content"]) for call in fake_llm.calls[before:] for m in call["messages"])
        return reply, prompts_sent

    reply, sent = ask(support_token, "What is the salary range for this job?")
    assert "3 to 4 lakh" in reply
    assert "12 lakh" not in sent and "Bengaluru" not in sent  # the other role never reaches the LLM

    reply, sent = ask(analyst_token, "What is the salary range for this job?")
    assert "9 to 12 lakh" in reply
    assert "3 to 4 lakh" not in sent and "Pune" not in sent

    # Asking about the other role by name doesn't help: only this screening's text is searched.
    reply, sent = ask(support_token, "What is the salary for the Data Analyst role in Bengaluru?")
    assert "12 lakh" not in reply and "12 lakh" not in sent


def test_search_only_returns_chunks_of_the_given_screening(client: TestClient) -> None:
    setup_recruiter(client, "owner@example.com")
    setup_recruiter(client, "other@example.com", analyst_payload())
    embedder = FakeEmbedder()
    with session_factory()() as db:
        support, analyst = db.query(Screening).order_by(Screening.id).all()
        for screening in (support, analyst):
            index_screening(db, screening, embedder)
        db.commit()
        results = search(db, support.id, "Data Analyst salary Bengaluru lakh", embedder, top_k=10)
    assert results and all("Bengaluru" not in text and "spreadsheets" not in text for text in results)
