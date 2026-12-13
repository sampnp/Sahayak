"""When things go wrong: the LLM times out, or a voice call drops and the candidate reconnects.

Nothing may be lost or counted twice, and the candidate should never wait minutes in silence.
"""

import asyncio
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from pipecat.frames.frames import EndWorkerFrame, TranscriptionFrame, TTSSpeakFrame, VADUserStoppedSpeakingFrame
from pipecat.tests.utils import SleepFrame, run_test
from pydantic import SecretStr

from sahayak.config import Settings
from sahayak.db import session_factory
from sahayak.fakes import FakeEmbedder, FakeLLM
from sahayak.interview.engine import EngineReply, InterviewEngine
from sahayak.interview.state_machine import Phase
from sahayak.llm import OpenAICompatibleLLM
from sahayak.models import Candidate, Turn
from tests.conftest import create_candidate
from tests.test_scoring import finish_interview, quoting_judge
from tests.test_voice import FakeEngine, make_processor, one_turn

ANSWER = "I handled about forty customer calls a day at my last job and solved most issues."


def timeout_error() -> openai.APITimeoutError:
    return openai.APITimeoutError(request=httpx.Request("POST", "http://llm.test/v1/chat/completions"))


def count_turns() -> int:
    with session_factory()() as db:
        return db.query(Turn).count()


# ---------- LLM timeouts ----------
class NeverAnswers(BaseHTTPRequestHandler):
    """A local stand-in for an LLM provider that hangs: it accepts requests and never replies in time."""

    requests_seen = 0

    def do_POST(self) -> None:  # noqa: N802 (name required by BaseHTTPRequestHandler)
        NeverAnswers.requests_seen += 1
        time.sleep(1.5)

    def log_message(self, *_args: Any) -> None:  # keep the test output quiet
        pass


def test_live_calls_give_up_sooner_than_background_calls(settings: Settings) -> None:
    """Against a real (local) HTTP server: the timeout and the number of tries are what we configured."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), NeverAnswers)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    llm = OpenAICompatibleLLM(
        settings.model_copy(
            update={
                "llm_api_key": SecretStr("test-key"),
                "llm_base_url": f"http://127.0.0.1:{server.server_port}/v1",
                "llm_interactive_timeout_seconds": 0.3,
                "llm_interactive_max_retries": 1,
                "llm_timeout_seconds": 0.3,
                "llm_max_retries": 2,
            }
        )
    )
    try:
        for interactive, expected_tries in ((True, 2), (False, 3)):
            NeverAnswers.requests_seen = 0
            with pytest.raises(openai.APITimeoutError):
                llm.complete([{"role": "user", "content": "hi"}], name="test", interactive=interactive)
            assert NeverAnswers.requests_seen == expected_tries  # first try + retries: timeouts are retried
    finally:
        server.shutdown()


def test_the_engine_marks_its_calls_as_live(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    client.post(f"/interview/{token}/message", json={"text": "What is the salary for this job?"})  # needs a written reply
    fake_llm.judge = quoting_judge
    finish_interview(client, token)

    live = [call["name"] for call in fake_llm.calls if call["interactive"]]
    background = [call["name"] for call in fake_llm.calls if not call["interactive"]]
    assert {"classify", "reply"} <= set(live)  # a candidate is waiting for these
    assert background and all(name.startswith("score") for name in background)  # patient settings


def test_a_timeout_mid_interview_loses_nothing_and_can_be_sent_again(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    real_complete = fake_llm.complete
    failures: list[str] = []

    def times_out_once(messages: list, **kwargs: Any):  # type: ignore[no-untyped-def]
        if kwargs.get("name") == "classify" and not failures:
            failures.append("classify")
            raise timeout_error()
        return real_complete(messages, **kwargs)

    monkeypatch.setattr(fake_llm, "complete", times_out_once)
    body = {"text": ANSWER, "client_turn_id": "turn-0001"}
    response = client.post(f"/interview/{token}/message", json=body)
    assert response.status_code == 503
    assert "try again" in response.json()["detail"]
    assert count_turns() == 1  # only the greeting: the half-handled answer was not kept

    retry = client.post(f"/interview/{token}/message", json=body)  # the page's "Send again"
    assert retry.status_code == 200
    assert "Question number 2" in retry.json()["reply"]
    assert count_turns() == 3  # greeting, the answer once, the reply


def test_a_timeout_while_scoring_can_be_retried_later(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    def judge_times_out(_messages: list) -> str:
        raise timeout_error()

    fake_llm.judge = judge_times_out
    candidate_id, token = create_candidate(client, auth_headers)
    finish_interview(client, token)
    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["status"] == "completed"  # the interview itself is safe
    assert report["report_status"] == "failed"

    fake_llm.judge = quoting_judge
    assert client.post(f"/candidates/{candidate_id}/rescore", headers=auth_headers).status_code == 202
    assert client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()["report_status"] == "ready"


# ---------- Voice: disconnects and reconnects ----------
def test_speech_cut_off_by_a_disconnect_is_not_sent() -> None:
    """Only a finished turn goes to the engine. If the call drops mid-answer, nothing half-heard is saved."""
    engine = FakeEngine(EngineReply("Thanks.", Phase.QUESTION, finished=False))
    frames = [VADUserStoppedSpeakingFrame(), TranscriptionFrame("I handled angry", "user", "now"), SleepFrame(0.3)]
    asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.heard == []


def test_a_failed_voice_turn_keeps_the_call_going() -> None:
    class TimingOutEngine(FakeEngine):
        async def reply_to(self, text: str) -> EngineReply:
            self.heard.append(text)
            raise timeout_error()

    engine = TimingOutEngine(EngineReply("unused", Phase.QUESTION, finished=False))
    processor = make_processor(engine)
    down, up = asyncio.run(run_test(processor, frames_to_send=one_turn()))
    spoken = " ".join(frame.text for frame in down if isinstance(frame, TTSSpeakFrame))
    assert "say that again" in spoken
    assert not processor.finished and not any(isinstance(frame, EndWorkerFrame) for frame in up)


def test_reconnecting_resumes_without_losing_or_repeating_the_answer(
    client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    """The call dropped while the engine was answering. The engine still saved the answer and its
    reply; reconnecting says that reply again and adds nothing, and the next answer goes on from there."""
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    reply = client.post(f"/interview/{token}/message", json={"text": ANSWER}).json()["reply"]
    turns = count_turns()

    with session_factory()() as db:  # what the voice pipeline does when the browser connects again
        engine = InterviewEngine(db, FakeLLM(), FakeEmbedder(), settings)
        resumed = engine.start(db.get(Candidate, candidate_id), channel="voice")
    assert resumed.text == reply  # the candidate hears the reply they missed
    assert count_turns() == turns  # nothing new saved, nothing duplicated

    next_reply = client.post(f"/interview/{token}/message", json={"text": ANSWER}).json()["reply"]
    assert "Question number 3" in next_reply
