"""Screenings, candidates, reports and deleting a candidate's data."""

from fastapi.testclient import TestClient

from sahayak.config import Settings
from sahayak.db import session_factory
from sahayak.models import (
    Candidate,
    ConsentRecord,
    InterviewSession,
    Report,
    Turn,
)
from tests.conftest import register_and_login, screening_payload


def create_screening(client: TestClient, headers: dict[str, str]) -> dict:
    response = client.post("/screenings", json=screening_payload(), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_and_list_screenings(client: TestClient, auth_headers: dict[str, str]) -> None:
    screening = create_screening(client, auth_headers)
    assert [q["position"] for q in screening["questions"]] == [1, 2, 3, 4, 5]
    listed = client.get("/screenings", headers=auth_headers).json()
    assert [s["id"] for s in listed] == [screening["id"]]


def test_question_count_must_be_5_to_8(client: TestClient, auth_headers: dict[str, str]) -> None:
    for count in (4, 9):
        response = client.post("/screenings", json=screening_payload(count), headers=auth_headers)
        assert response.status_code == 422


def test_recruiters_only_see_their_own_data(client: TestClient, auth_headers: dict[str, str]) -> None:
    screening = create_screening(client, auth_headers)
    other = register_and_login(client, "other@example.com")
    assert client.get("/screenings", headers=other).json() == []
    assert client.get(f"/screenings/{screening['id']}", headers=other).status_code == 404
    url = f"/screenings/{screening['id']}/candidates"
    assert client.post(url, json={"name": "X"}, headers=other).status_code == 404


def test_add_candidate_gives_unique_expiring_link(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    screening = create_screening(client, auth_headers)
    url = f"/screenings/{screening['id']}/candidates"
    first = client.post(url, json={"name": "Asha"}, headers=auth_headers).json()
    second = client.post(url, json={"name": "Ravi"}, headers=auth_headers).json()
    assert first["link"] != second["link"]
    assert "/?token=" in first["link"]  # root URL, not /interview (see DECISIONS D12)
    assert len(first["link"].split("token=")[1]) >= 40  # long random token
    assert first["status"] == "invited"
    assert first["link_expires_at"] > first["created_at"]
    names = {c["name"] for c in client.get(url, headers=auth_headers).json()}
    assert names == {"Asha", "Ravi"}


def test_report_shows_transcript_and_scores(client: TestClient, auth_headers: dict[str, str]) -> None:
    screening = create_screening(client, auth_headers)
    candidate = client.post(
        f"/screenings/{screening['id']}/candidates", json={"name": "Asha"}, headers=auth_headers
    ).json()
    with session_factory()() as db:
        session = InterviewSession(candidate_id=candidate["id"], state="done")
        session.turns = [
            Turn(speaker="agent", text="Tell me about yourself.", question_position=1),
            Turn(speaker="candidate", text="I worked in a call centre.", question_position=1),
        ]
        db.add(session)
        db.add(
            Report(
                candidate_id=candidate["id"],
                status="ready",
                summary="Good fit.",
                recommendation="Advance",
                question_scores=[
                    {"position": 1, "score": 4, "quotes": ["I worked in a call centre."],
                     "reason": "Relevant experience.", "verified": True}
                ],
            )
        )
        db.commit()

    report = client.get(f"/candidates/{candidate['id']}/report", headers=auth_headers).json()
    assert [t["speaker"] for t in report["transcript"]] == ["agent", "candidate"]
    assert report["recommendation"] == "Advance"
    assert report["scores"][0]["question"].startswith("Question number 1")


def test_delete_candidate_removes_everything(
    client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    screening = create_screening(client, auth_headers)
    candidate = client.post(
        f"/screenings/{screening['id']}/candidates", json={"name": "Asha"}, headers=auth_headers
    ).json()
    candidate_id = candidate["id"]

    recording = settings.data_dir / "recordings" / f"{candidate_id}.wav"
    recording.parent.mkdir(parents=True)
    recording.write_bytes(b"fake audio")
    with session_factory()() as db:
        row = db.get(Candidate, candidate_id)
        row.recording_path = f"recordings/{candidate_id}.wav"
        session = InterviewSession(candidate_id=candidate_id, state="done")
        session.turns = [Turn(speaker="candidate", text="Hello")]
        db.add_all([session, ConsentRecord(candidate_id=candidate_id, notice_version="v1")])
        db.add(Report(candidate_id=candidate_id, status="ready"))
        db.commit()

    assert client.get(f"/candidates/{candidate_id}", headers=auth_headers).json()["has_recording"]
    audio = client.get(f"/candidates/{candidate_id}/recording", headers=auth_headers)
    assert audio.status_code == 200 and audio.content == b"fake audio"
    assert client.delete(f"/candidates/{candidate_id}", headers=auth_headers).status_code == 204

    assert not recording.exists()
    assert client.get(f"/candidates/{candidate_id}", headers=auth_headers).status_code == 404
    with session_factory()() as db:
        for table in (Candidate, InterviewSession, Turn, ConsentRecord, Report):
            assert db.query(table).count() == 0, table.__name__
