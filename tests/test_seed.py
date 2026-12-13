"""The demo seed script creates a working demo, and running it twice creates nothing new."""

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from sahayak.config import Settings
from scripts.seed_demo import seed
from scripts.seed_samples import RUNS_DIR, add_samples, remove_samples


def test_seed_creates_a_working_demo_and_is_repeatable(client: TestClient, settings: Settings) -> None:
    first_link = seed(settings)
    second_link = seed(settings)
    # Same waiting candidate, no duplicates. The link is new each time (only hashes are stored),
    # and the old one stops working.
    assert first_link != second_link
    assert client.get(f"/interview/{first_link.split('token=')[1]}").status_code == 404

    login = client.post(
        "/auth/login",
        json={"email": settings.demo_recruiter_email, "password": settings.demo_recruiter_password.get_secret_value()},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    screenings = client.get("/screenings", headers=headers).json()
    assert len(screenings) == 1
    assert screenings[0]["role"] == "Customer Support Executive"
    assert len(screenings[0]["questions"]) == 6

    token = second_link.split("token=")[1]
    response = client.post(f"/interview/{token}/start", json={"accept_consent": True})
    assert response.status_code == 200
    assert "six short questions" in response.json()["reply"]


def test_samples_load_eval_runs_once_and_can_be_removed(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    shutil.copy(RUNS_DIR / "normal_fresher.json", runs_dir)
    seed(settings)
    assert add_samples(settings, runs_dir) == 1
    assert add_samples(settings, runs_dir) == 0  # already loaded

    login = client.post(
        "/auth/login",
        json={"email": settings.demo_recruiter_email, "password": settings.demo_recruiter_password.get_secret_value()},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    screening_id = client.get("/screenings", headers=headers).json()[0]["id"]
    analytics = client.get(f"/screenings/{screening_id}/analytics", headers=headers).json()
    assert analytics["scored_candidates"] == 1
    assert sum(analytics["recommendation_counts"].values()) == 1

    assert remove_samples() == 1
    names = [c["name"] for c in client.get(f"/screenings/{screening_id}/candidates", headers=headers).json()]
    assert names == ["Demo Candidate"]
