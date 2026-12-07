"""Recruiter registration, login and protected endpoints."""

from fastapi.testclient import TestClient

from sahayak.security import hash_password, verify_password


def test_password_is_hashed_and_verifiable() -> None:
    hashed = hash_password("password123")
    assert hashed != "password123"
    assert verify_password("password123", hashed)
    assert not verify_password("wrong-password", hashed)


def test_register_then_login(client: TestClient) -> None:
    response = client.post("/auth/register", json={"email": "A@Example.com", "password": "password123"})
    assert response.status_code == 201
    assert response.json()["email"] == "a@example.com"  # stored in lower case
    assert "password" not in str(response.json())

    login = client.post("/auth/login", json={"email": "a@example.com", "password": "password123"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == "a@example.com"


def test_duplicate_email_is_rejected(client: TestClient) -> None:
    body = {"email": "a@example.com", "password": "password123"}
    client.post("/auth/register", json=body)
    assert client.post("/auth/register", json=body).status_code == 409


def test_wrong_password_is_rejected(client: TestClient) -> None:
    client.post("/auth/register", json={"email": "a@example.com", "password": "password123"})
    response = client.post("/auth/login", json={"email": "a@example.com", "password": "nope-nope"})
    assert response.status_code == 401


def test_short_password_is_rejected(client: TestClient) -> None:
    response = client.post("/auth/register", json={"email": "a@example.com", "password": "short"})
    assert response.status_code == 422


def test_protected_endpoint_needs_a_valid_token(client: TestClient) -> None:
    assert client.get("/screenings").status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/screenings", headers=bad).status_code == 401
