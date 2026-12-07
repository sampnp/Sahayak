"""The demo seed script creates a working demo, and running it twice changes nothing."""

from fastapi.testclient import TestClient

from sahayak.config import Settings
from scripts.seed_demo import seed


def test_seed_creates_a_working_demo_and_is_repeatable(client: TestClient, settings: Settings) -> None:
    first_link = seed(settings)
    second_link = seed(settings)
    assert first_link == second_link  # same waiting candidate, no duplicates

    login = client.post(
        "/auth/login",
        json={"email": settings.demo_recruiter_email, "password": settings.demo_recruiter_password.get_secret_value()},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    screenings = client.get("/screenings", headers=headers).json()
    assert len(screenings) == 1
    assert screenings[0]["role"] == "Customer Support Executive"
    assert len(screenings[0]["questions"]) == 6

    token = first_link.split("token=")[1]
    response = client.post(f"/interview/{token}/start", json={"accept_consent": True})
    assert response.status_code == 200
    assert "six short questions" in response.json()["reply"]
