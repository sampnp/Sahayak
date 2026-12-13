"""Voice parts that can be tested without a microphone: the interview processor, latency, STT config."""

import asyncio
import time

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    EndWorkerFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.tests.utils import SleepFrame, run_test

from sahayak.config import Settings
from sahayak.interview.engine import EngineReply
from sahayak.interview.state_machine import Phase
from sahayak.voice.interview_processor import CandidateTurnEndedFrame, InterviewProcessor, speech_chunks, split_sentences
from sahayak.voice.latency import LatencyTracker, TurnLatency
from sahayak.voice.speech import stt_config_for


class FakeEngine:
    """Stands in for the interview engine: records what it heard, returns a fixed reply."""

    def __init__(self, reply: EngineReply) -> None:
        self.reply = reply
        self.heard: list[str] = []
        self.latencies: list[tuple[int, TurnLatency]] = []

    async def start(self) -> EngineReply:
        return EngineReply("Hello, let's begin.", Phase.QUESTION, finished=False)

    async def reply_to(self, text: str) -> EngineReply:
        self.heard.append(text)
        return self.reply

    async def save_latency(self, turn_id: int, latency: TurnLatency) -> None:
        self.latencies.append((turn_id, latency))


def make_processor(engine: FakeEngine) -> InterviewProcessor:
    return InterviewProcessor(start_interview=engine.start, reply_to=engine.reply_to, save_latency=engine.save_latency)


def one_turn(*extra_frames) -> list:  # type: ignore[no-untyped-def]
    """The frames of one candidate turn: speech stops, two transcript pieces, end of turn."""
    return [
        VADUserStoppedSpeakingFrame(),
        TranscriptionFrame("I handled angry customers", "user", "now"),
        TranscriptionFrame("by listening first.", "user", "now"),
        CandidateTurnEndedFrame(),
        SleepFrame(0.3),  # let the background engine call finish
        *extra_frames,
    ]


def test_turn_goes_to_the_engine_and_reply_goes_to_tts() -> None:
    engine = FakeEngine(EngineReply("Thank you. Next question?", Phase.QUESTION, finished=False, agent_turn_id=7))
    down, _up = asyncio.run(run_test(make_processor(engine), frames_to_send=one_turn()))
    assert engine.heard == ["I handled angry customers by listening first."]  # both pieces, one turn
    spoken = [frame.text for frame in down if isinstance(frame, TTSSpeakFrame)]
    assert spoken == ["Thank you.", "Next question?"]  # one frame per sentence, for faster first audio
    # The candidate's own words must never reach text-to-speech.
    assert not any(isinstance(frame, TranscriptionFrame) for frame in down)


def test_closing_reply_ends_the_call() -> None:
    engine = FakeEngine(EngineReply("Thank you for your time.", Phase.DONE, finished=True, agent_turn_id=9))
    processor = make_processor(engine)
    _down, up = asyncio.run(run_test(processor, frames_to_send=one_turn()))
    assert any(isinstance(frame, EndWorkerFrame) for frame in up)
    assert processor.completed_interview


def test_latency_is_saved_on_the_agent_turn() -> None:
    engine = FakeEngine(EngineReply("Thanks.", Phase.QUESTION, finished=False, agent_turn_id=7))
    asyncio.run(run_test(make_processor(engine), frames_to_send=one_turn(BotStartedSpeakingFrame())))
    assert len(engine.latencies) == 1
    turn_id, latency = engine.latencies[0]
    assert turn_id == 7
    assert latency.total_ms >= latency.llm_ms >= 0
    assert latency.total_ms >= latency.tts_ms >= 0


def test_latency_tracker_splits_the_time() -> None:
    tracker = LatencyTracker()
    assert tracker.audio_started() is None  # nothing measured yet (e.g. the greeting)
    tracker.vad_stopped()
    time.sleep(0.02)
    tracker.transcript_received()
    tracker.turn_ended()
    time.sleep(0.02)
    tracker.reply_ready()
    time.sleep(0.02)
    latency = tracker.audio_started()
    assert latency is not None
    assert latency.stt_ms >= 10 and latency.llm_ms >= 10 and latency.tts_ms >= 10
    assert latency.total_ms >= latency.stt_ms + latency.llm_ms + latency.tts_ms - 5


def test_language_mode_reaches_speech_to_text() -> None:
    settings = Settings(
        _env_file=None, stt_model_bilingual="my-hinglish-whisper", stt_base_url_bilingual="http://localhost:9000/v1"
    )
    english = stt_config_for("english", settings)
    assert (english.model, english.language) == ("whisper-large-v3-turbo", "en")
    bilingual = stt_config_for("bilingual", settings)
    assert bilingual.model == "my-hinglish-whisper"
    assert bilingual.base_url == "http://localhost:9000/v1"
    assert bilingual.language is None  # auto-detect Hindi/English/Hinglish


# ---------- Recording safety (bug found in the first browser test) ----------
def test_recording_is_appended_not_overwritten(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import wave

    from sahayak.voice.recording import append_wav

    path = tmp_path / "recordings" / "candidate-1.wav"
    append_wav(path, b"\x01\x00" * 24000, 24000, 1)  # 1 second
    append_wav(path, b"\x02\x00" * 12000, 24000, 1)  # reconnect: 0.5 seconds more
    with wave.open(str(path), "rb") as wav_file:
        assert wav_file.getnframes() == 36000


def test_call_to_a_finished_interview_is_not_recorded() -> None:
    engine = FakeEngine(EngineReply("Thanks.", Phase.QUESTION, finished=False))
    processor = make_processor(engine)

    async def already_finished() -> EngineReply:
        return EngineReply("This interview is already finished.", Phase.DONE, finished=True)

    processor._start_interview = already_finished
    asyncio.run(processor.greet())
    assert processor.ran_interview is False
    assert processor.finished is True  # the call ends straight away


def test_voice_session_refused_after_the_interview_ends(client, auth_headers) -> None:  # type: ignore[no-untyped-def]
    from sahayak.db import session_factory
    from sahayak.models import Candidate
    from tests.conftest import create_candidate

    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    assert "session_id" in client.post(f"/voice/{token}/session").json()
    with session_factory()() as db:
        db.get(Candidate, candidate_id).status = "completed"
        db.commit()
    assert client.post(f"/voice/{token}/session").status_code == 409


def test_voice_session_needs_consent(client, auth_headers) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import create_candidate

    _candidate_id, token = create_candidate(client, auth_headers)
    assert client.post(f"/voice/{token}/session").status_code == 403
    assert client.post("/voice/not-a-real-token/session").status_code == 404


def test_unknown_voice_session_is_rejected(client) -> None:  # type: ignore[no-untyped-def]
    response = client.post("/voice/sessions/made-up-id/offer", json={"sdp": "v=0", "type": "offer"})
    assert response.status_code == 404


def test_voice_page_and_its_files_are_served(client) -> None:  # type: ignore[no-untyped-def]
    page = client.get("/voice/any-token")
    assert page.status_code == 200
    assert "Start voice interview" in page.text
    assert client.get("/voice-static/voice.js").status_code == 200
    assert client.get("/voice-static/voice.css").status_code == 200


def test_long_first_sentence_is_split_at_a_comma() -> None:
    """Kokoro renders a whole chunk before it plays, so a short first chunk means sooner audio (D56)."""
    long_first = "That's a good question, and a recruiter will follow up with you on it. Anything else?"
    assert speech_chunks(long_first) == [
        "That's a good question,",
        "and a recruiter will follow up with you on it.",
        "Anything else?",
    ]
    # Short first sentences, and commas too near the start, are left alone.
    assert speech_chunks("Thank you, Asha. Next question?") == ["Thank you, Asha.", "Next question?"]
    no_good_comma = "Sure, could you tell me a little more about how you handled that difficult customer call?"
    assert speech_chunks(no_good_comma) == [no_good_comma]
    # Only the first sentence is split: later ones render while earlier ones play.
    later = "Thanks. Tell me about a time you helped a customer, and what you did to solve their problem."
    assert speech_chunks(later) == split_sentences(later)


def _voice_reply_turn(candidate_id: int) -> int:
    """Add an agent reply to the candidate's interview, as the voice pipeline would. Returns its id."""
    from sahayak.db import session_factory
    from sahayak.models import Candidate, Turn

    with session_factory()() as db:
        session = db.get(Candidate, candidate_id).sessions[-1]
        turn = Turn(session_id=session.id, speaker="agent", text="Thank you. Next question?")
        db.add(turn)
        db.commit()
        return turn.id


def test_browser_latency_is_saved_once_on_the_latest_reply(client, auth_headers) -> None:  # type: ignore[no-untyped-def]
    from sahayak.db import session_factory
    from sahayak.models import Turn
    from tests.conftest import create_candidate

    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    first = _voice_reply_turn(candidate_id)
    latest = _voice_reply_turn(candidate_id)

    assert client.post(f"/voice/{token}/latency", json={"ms": 2345.67}).json() == {"saved": True}
    # A repeat (a retry, a second tab) doesn't overwrite the first measurement.
    assert client.post(f"/voice/{token}/latency", json={"ms": 99}).json() == {"saved": False}
    with session_factory()() as db:
        assert db.get(Turn, latest).latency_browser_ms == 2345.7
        assert db.get(Turn, first).latency_browser_ms is None


def test_browser_latency_rejects_bad_numbers_and_bad_links(client, auth_headers) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import create_candidate

    _candidate_id, token = create_candidate(client, auth_headers)
    assert client.post(f"/voice/{token}/latency", json={"ms": 500}).status_code == 403  # no consent yet
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    for bad in (0, -5, 60_001):
        assert client.post(f"/voice/{token}/latency", json={"ms": bad}).status_code == 422
    assert client.post("/voice/not-a-real-token/latency", json={"ms": 500}).status_code == 404


def test_latency_report_counts_server_and_browser_numbers_separately(client, auth_headers) -> None:  # type: ignore[no-untyped-def]
    from sahayak.db import session_factory
    from sahayak.models import Turn
    from scripts.latency_report import latency_table
    from tests.conftest import create_candidate

    assert latency_table().startswith("No voice turns")
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    old, new = _voice_reply_turn(candidate_id), _voice_reply_turn(candidate_id)
    with session_factory()() as db:
        for turn_id, browser in ((old, None), (new, 3000.0)):
            turn = db.get(Turn, turn_id)
            turn.latency_stt_ms, turn.latency_llm_ms, turn.latency_tts_ms = 500.0, 800.0, 600.0
            turn.latency_total_ms, turn.latency_browser_ms = 2400.0, browser
        db.commit()

    table = latency_table()
    assert "| Server total (VAD stop -> first audio sent) | 2 | 2400 | 2400 |" in table
    assert "| Browser (candidate quiet -> reply heard) | 1 | 3000 | 3000 |" in table
