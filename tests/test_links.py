"""Candidate links: only a hash is stored, a lost link can be replaced, finished links reveal nothing."""

import hashlib
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from sahayak.config import PROJECT_ROOT
from sahayak.db import session_factory
from sahayak.models import Candidate, CandidateStatus
from sahayak.security import hash_link_token
from tests.conftest import create_candidate, register_and_login

ANSWER = "I handled about forty customer calls a day at my last job and solved most issues."


def test_only_the_hash_of_the_token_is_stored(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, token = create_candidate(client, auth_headers)
    with session_factory()() as db:
        candidate = db.get(Candidate, candidate_id)
        assert candidate.link_token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in candidate.link_token_hash
    assert client.get(f"/interview/{token}").status_code == 200  # the link works through its hash


def test_the_link_is_shown_only_when_it_is_made(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, _ = create_candidate(client, auth_headers)
    candidate = client.get(f"/candidates/{candidate_id}", headers=auth_headers).json()
    assert candidate["link"] is None
    listed = client.get(f"/screenings/{candidate['screening_id']}/candidates", headers=auth_headers).json()
    assert [c["link"] for c in listed] == [None]


def test_a_new_link_replaces_the_old_one_and_resumes_the_interview(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    candidate_id, old_token = create_candidate(client, auth_headers)
    client.post(f"/interview/{old_token}/start", json={"accept_consent": True})
    client.post(f"/interview/{old_token}/message", json={"text": ANSWER})

    response = client.post(f"/candidates/{candidate_id}/new-link", headers=auth_headers)
    assert response.status_code == 200
    new_token = response.json()["link"].split("token=")[1]
    assert new_token != old_token

    assert client.get(f"/interview/{old_token}").status_code == 404  # the old link stops working
    info = client.get(f"/interview/{new_token}").json()
    assert info["status"] == "in_progress"
    assert len(info["transcript"]) == 3  # same interview: greeting, answer, reply
    reply = client.post(f"/interview/{new_token}/message", json={"text": ANSWER}).json()["reply"]
    assert "Question number 3" in reply  # continues where it was


def test_new_links_only_for_active_interviews_of_your_own(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, _ = create_candidate(client, auth_headers)
    other_recruiter = register_and_login(client, "other@example.com")
    assert client.post(f"/candidates/{candidate_id}/new-link", headers=other_recruiter).status_code == 404

    for status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED, CandidateStatus.CANCELLED):
        with session_factory()() as db:
            db.get(Candidate, candidate_id).status = status
            db.commit()
        assert client.post(f"/candidates/{candidate_id}/new-link", headers=auth_headers).status_code == 409


def test_a_finished_interview_link_shows_no_transcript(client: TestClient, auth_headers: dict[str, str]) -> None:
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    for _ in range(6):
        client.post(f"/interview/{token}/message", json={"text": ANSWER})
    assert client.post(f"/interview/{token}/message", json={"text": "No, that's all. Thank you!"}).json()["finished"]

    info = client.get(f"/interview/{token}").json()
    assert info["status"] == "completed"
    assert info["transcript"] == []  # someone with an old link can't read the answers
    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert len(report["transcript"]) > 10  # the recruiter still sees everything


def test_migration_keeps_links_that_were_already_sent(tmp_path: Path) -> None:
    """A database from before hashing: its plain tokens become hashes, so sent links keep working."""
    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.attributes["database_url"] = url
    config.attributes["configure_logger"] = False
    command.upgrade(config, "d2e3f4a5b6c7")  # the version just before hashing

    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO recruiters (id, email, password_hash, created_at) VALUES (1, 'r@x.com', 'x', '2026-12-01')"))
        connection.execute(text(
            "INSERT INTO screenings (id, recruiter_id, role, required_skills, job_description, company_faq, language_mode, created_at) "
            "VALUES (1, 1, 'Role', '[]', 'JD', '', 'english', '2026-12-01')"
        ))
        connection.execute(text(
            "INSERT INTO candidates (id, screening_id, name, link_token, link_expires_at, status, created_at) "
            "VALUES (1, 1, 'Asha', 'old-plain-token', '2027-01-01', 'invited', '2026-12-01')"
        ))
    command.upgrade(config, "head")

    with engine.connect() as connection:
        stored = connection.execute(text("SELECT link_token_hash FROM candidates WHERE id = 1")).scalar_one()
        columns = [row[1] for row in connection.execute(text("PRAGMA table_info(candidates)"))]
    engine.dispose()
    assert stored == hash_link_token("old-plain-token")
    assert "link_token" not in columns  # the plain token is gone
