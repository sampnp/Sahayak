"""Small HTTP client for the Sahayak API. The dashboard never touches the database directly."""

import os
from pathlib import Path
from typing import Any

import requests
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class DashboardSettings(BaseSettings):
    """Only what the dashboard needs, read from the same .env as the API."""

    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")
    api_base_url: str = "http://localhost:8000"  # where this app reaches the API
    public_api_url: str = "http://localhost:8000"  # where the candidate's browser reaches it (voice)


_settings = DashboardSettings()
API_BASE_URL = os.environ.get("API_BASE_URL") or _settings.api_base_url
PUBLIC_API_URL = os.environ.get("PUBLIC_API_URL") or _settings.public_api_url


class ApiError(Exception):
    """An error from the API, with a message that is safe to show on screen."""


def call(method: str, path: str, token: str | None = None, json: Any = None, timeout: float = 120) -> Any:
    """Send one request. Returns the JSON body (or raw bytes for files). Raises ApiError."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = requests.request(method, f"{API_BASE_URL}{path}", json=json, headers=headers, timeout=timeout)
    except requests.RequestException as error:
        raise ApiError(f"Can't reach the API at {API_BASE_URL}. Is it running?") from error
    if response.status_code >= 400:
        raise ApiError(_error_message(response))
    if response.status_code == 204 or not response.content:
        return None
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return response.content


def _error_message(response: requests.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        return f"Error {response.status_code}"
    if isinstance(detail, list):  # validation errors: list of {loc, msg}
        return "; ".join(f"{'.'.join(str(p) for p in item['loc'][1:])}: {item['msg']}" for item in detail)
    return str(detail or f"Error {response.status_code}")
