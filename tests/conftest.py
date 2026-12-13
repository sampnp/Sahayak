"""Shared test setup: a fresh temporary database and settings for every test.

Tests never touch data/sahayak.db, never read .env and never call a real LLM.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sahayak.api.deps import embedder_dependency, llm_dependency
from sahayak.api.main import app
from sahayak.config import Settings, get_settings
from sahayak.db import configure_database
from sahayak.fakes import FakeEmbedder, FakeLLM


@pytest.fixture(autouse=True)
def no_tracing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never send traces to Langfuse, even if your .env has Langfuse keys."""
    monkeypatch.setattr("sahayak.tracing.get_langfuse", lambda: None)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # _env_file=None: ignore the real .env, so tests need no keys.
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        # The fake embedder's similarities are on a different scale from the real model's, so
        # tests don't use the threshold; tests/test_citations.py sets it on purpose.
        retrieval_min_similarity=0.0,
    )


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def client(settings: Settings, fake_llm: FakeLLM) -> Iterator[TestClient]:
    configure_database(settings.database_url)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[llm_dependency] = lambda: fake_llm
    app.dependency_overrides[embedder_dependency] = FakeEmbedder
    with TestClient(app) as test_client:  # "with" runs startup, which creates the tables
        yield test_client
    app.dependency_overrides.clear()


def register_and_login(client: TestClient, email: str = "rec@example.com") -> dict[str, str]:
    """Create a recruiter and return the Authorization header for them."""
    password = "password123"
    assert client.post("/auth/register", json={"email": email, "password": password}).status_code == 201
    response = client.post("/auth/login", json={"email": email, "password": password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    return register_and_login(client)


def screening_payload(question_count: int = 5) -> dict[str, Any]:
    return {
        "role": "Customer Support Executive",
        "required_skills": ["communication", "problem solving"],
        "job_description": "Handle customer calls and chats for our online store. Shift 9 AM to 6 PM.",
        "company_faq": "Salary range is 3 to 4 lakh per year. Office is in Pune.",
        "language_mode": "english",
        "questions": [
            {
                "text": f"Question number {n}: tell me about your experience?",
                "rubric_1": "No relevant example.",
                "rubric_3": "A general example without detail.",
                "rubric_5": "A specific example with actions and result.",
            }
            for n in range(1, question_count + 1)
        ],
    }


def create_candidate(client: TestClient, headers: dict[str, str], question_count: int = 5) -> tuple[int, str]:
    """Create a screening and one candidate. Returns (candidate id, link token)."""
    screening = client.post("/screenings", json=screening_payload(question_count), headers=headers).json()
    candidate = client.post(
        f"/screenings/{screening['id']}/candidates", json={"name": "Asha Verma"}, headers=headers
    ).json()
    return candidate["id"], candidate["link"].split("token=")[1]
