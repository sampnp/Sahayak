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
from sahayak.voice.interview_processor import CandidateTurnEndedFrame, InterviewProcessor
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
