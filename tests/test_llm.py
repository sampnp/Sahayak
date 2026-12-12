"""The LLM wrapper's handling of a Groq quirk, and the engine's fallback when a reply call fails."""

from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import BadRequestError

from sahayak.config import Settings
from sahayak.fakes import FakeLLM
from sahayak.interview import prompts
from sahayak.llm import OpenAICompatibleLLM
from tests.conftest import create_candidate


def bad_request(message: str) -> BadRequestError:
    response = httpx.Response(400, request=httpx.Request("POST", "https://example.test/chat/completions"))
    return BadRequestError(message, response=response, body=None)


class FlakyCompletions:
    """Fails the first call with the given error, then answers "Hello"."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    def create(self, **_options):  # type: ignore[no-untyped-def]
        self.calls += 1
        if self.calls == 1:
            raise self.error
        message = SimpleNamespace(content="Hello", tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


def llm_with(completions: FlakyCompletions) -> OpenAICompatibleLLM:
    llm = OpenAICompatibleLLM(Settings(_env_file=None, llm_api_key="test-key"))
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))  # type: ignore[assignment]
    return llm


def test_unrequested_tool_call_is_retried_once() -> None:
    completions = FlakyCompletions(bad_request("Tool choice is none, but model called a tool"))
    assert llm_with(completions).complete([{"role": "user", "content": "Hi"}], name="reply").text == "Hello"
    assert completions.calls == 2


def test_other_bad_requests_are_not_retried() -> None:
    completions = FlakyCompletions(bad_request("Invalid model name"))
    with pytest.raises(BadRequestError):
        llm_with(completions).complete([{"role": "user", "content": "Hi"}], name="reply")
    assert completions.calls == 1


class ReplyFailsLLM(FakeLLM):
    """Classifies normally, but every reply-writing call fails."""

    def complete(self, messages, *, name, **kwargs):  # type: ignore[no-untyped-def]
        if name == "reply":
            raise RuntimeError("LLM error")
        return super().complete(messages, name=name, **kwargs)


def test_interview_continues_when_the_reply_sentence_fails(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    from sahayak.api.deps import llm_dependency
    from sahayak.api.main import app

    app.dependency_overrides[llm_dependency] = ReplyFailsLLM
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    # Off topic: the redirect sentence is written by a separate "reply" call, which fails here.
    response = client.post(f"/interview/{token}/message", json={"text": "Did you watch the cricket match yesterday?"})
    assert response.status_code == 200
    assert response.json()["reply"].startswith(prompts.DEFAULT_REDIRECT)
    assert "Question number 1" in response.json()["reply"]
