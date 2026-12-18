"""Voice parts that can be tested without a microphone: the interview processor, latency, STT config."""

import asyncio
import time

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    EndWorkerFrame,
    InputAudioRawFrame,
    TTSSpeakFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.tests.utils import SleepFrame, run_test

from sahayak.config import Settings
from sahayak.interview.engine import CutOffs, EngineReply
from sahayak.interview.state_machine import Phase
from sahayak.voice.interview_processor import SORRY_DID_NOT_HEAR, InterviewProcessor, speech_chunks, split_sentences
from sahayak.voice.latency import LatencyTracker, TurnLatency
from sahayak.voice.speech import stt_config_for
from sahayak.voice.transcriber import CandidateTurnFrame, TurnTranscriber


class FakeEngine:
    """Stands in for the interview engine: records what it heard, returns a fixed reply."""

    def __init__(self, reply: EngineReply) -> None:
        self.reply = reply
        self.heard: list[str] = []
        self.continued: list[EngineReply | None] = []  # the earlier reply passed with each text
        self.cut_offs: list[CutOffs] = []  # the cut-off counts passed with each text (D77)
        self.latencies: list[tuple[int, TurnLatency]] = []

    async def start(self) -> EngineReply:
        return EngineReply("Hello, let's begin.", Phase.QUESTION, finished=False)

    async def reply_to(self, text: str, earlier: EngineReply | None = None, cut_offs: CutOffs = CutOffs()) -> EngineReply:
        self.heard.append(text)
        self.continued.append(earlier)
        self.cut_offs.append(cut_offs)
        return self.reply

    async def save_latency(self, turn_id: int, latency: TurnLatency) -> None:
        self.latencies.append((turn_id, latency))


def make_processor(engine: FakeEngine) -> InterviewProcessor:
    return InterviewProcessor(start_interview=engine.start, reply_to=engine.reply_to, save_latency=engine.save_latency)


def turn_end(text: str, *, failed: bool = False) -> list:  # type: ignore[no-untyped-def]
    """Speech stops, Pipecat ends the turn, then the whole turn's words arrive (D74)."""
    return [VADUserStoppedSpeakingFrame(), UserStoppedSpeakingFrame(), CandidateTurnFrame(text, failed=failed)]


def one_turn(*extra_frames) -> list:  # type: ignore[no-untyped-def]
    """The frames of one candidate turn."""
    return [
        *turn_end("I handled angry customers by listening first."),
        SleepFrame(0.3),  # let the background engine call finish
        *extra_frames,
    ]


def test_turn_goes_to_the_engine_and_reply_goes_to_tts() -> None:
    engine = FakeEngine(EngineReply("Thank you. Next question?", Phase.QUESTION, finished=False, agent_turn_id=7))
    down, _up = asyncio.run(run_test(make_processor(engine), frames_to_send=one_turn()))
    assert engine.heard == ["I handled angry customers by listening first."]
    spoken = [frame.text for frame in down if isinstance(frame, TTSSpeakFrame)]
    assert spoken == ["Thank you.", "Next question?"]  # one frame per sentence, for faster first audio
    # The candidate's own words must never reach text-to-speech.
    assert not any(isinstance(frame, CandidateTurnFrame) for frame in down)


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
    tracker.turn_ended()  # end-of-turn decision
    time.sleep(0.02)
    tracker.transcript_received()  # the whole answer transcribed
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
    # A shorter first sentence is split at a comma too (D76): "I understand," plays in about 0.4 s.
    assert speech_chunks("I understand, let's continue with the interview.") == [
        "I understand,",
        "let's continue with the interview.",
    ]
    # Short first sentences, and a comma right after the first word, are left alone.
    assert speech_chunks("Thank you, Asha. Next question?") == ["Thank you, Asha.", "Next question?"]
    assert speech_chunks("Sure, let me say it again.") == ["Sure, let me say it again."]
    # Only the first sentence is split: later ones render while earlier ones play.
    later = "Thanks. Tell me about a time you helped a customer, and what you did to solve their problem."
    assert speech_chunks(later) == split_sentences(later)


def test_long_first_sentence_without_a_comma_is_split_before_a_joining_word() -> None:
    """D76: the follow-up in the third real call had 13 words and no comma, so it played as one piece."""
    assert speech_chunks("Can you describe the specific steps you took to resolve the customer's issue?") == [
        "Can you describe the specific steps you took",
        "to resolve the customer's issue?",
    ]
    # A comma near the start doesn't count, so the joining word is used.
    assert speech_chunks("Sure, could you tell me a little more about how you handled that difficult customer call?") == [
        "Sure, could you tell me a little more",
        "about how you handled that difficult customer call?",
    ]
    # Never in the middle of a number range, never leaving a tiny piece, never for 10 words or fewer.
    salary = "The salary range is 3.2 to 4.2 lakh rupees per year as per the job description here."
    assert speech_chunks(salary) == [salary]
    assert speech_chunks("Could you please tell me a bit more detail about it?") == [
        "Could you please tell me a bit more detail about it?"
    ]
    short = "Can you describe a specific task you completed using Excel?"
    assert speech_chunks(short) == [short]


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



# ---------- Answers that continue after the turn ended (D73) ----------
def spoken(frames) -> list[str]:  # type: ignore[no-untyped-def]
    return [f.text for f in frames if isinstance(f, TTSSpeakFrame)]


def second_part(text: str = "and then I called her back.") -> list:  # type: ignore[no-untyped-def]
    return [
        VADUserStartedSpeakingFrame(),
        *turn_end(text),
        SleepFrame(0.3),
    ]


class SlowEngine(FakeEngine):
    """Takes a while to reply, like the real LLM, so the candidate can keep talking meanwhile."""

    async def reply_to(self, text: str, earlier: EngineReply | None = None, cut_offs: CutOffs = CutOffs()) -> EngineReply:
        await asyncio.sleep(0.2)
        return await super().reply_to(text, earlier, cut_offs)


def test_talking_again_before_the_reply_is_heard_continues_the_same_answer() -> None:
    engine = SlowEngine(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    frames = [
        *turn_end("I listened to her first"),
        SleepFrame(0.05),  # the engine is still thinking when the candidate goes on
        *second_part(),
        SleepFrame(0.4),  # two slow engine calls, one after the other
    ]
    down, _ = asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.heard == ["I listened to her first", "and then I called her back."]
    assert engine.continued[0] is None
    assert engine.continued[1] is engine.reply  # the first exchange is taken back and redone
    assert spoken(down) == ["Next question."]  # the reply to the first part was never spoken
    # D77: counted as a cut-off the candidate didn't hear (the agent hadn't started talking).
    assert engine.cut_offs == [CutOffs(), CutOffs(total=1, heard=0)]


def test_talking_again_just_after_the_reply_starts_continues_the_answer() -> None:
    engine = FakeEngine(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    frames = one_turn(BotStartedSpeakingFrame(), SleepFrame(0.1)) + second_part()
    asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.continued[1] is engine.reply
    assert engine.cut_offs[1] == CutOffs(total=1, heard=1)  # the agent's voice had started: heard (D77)


def test_cut_offs_add_up_over_an_answer_given_in_three_parts() -> None:
    engine = SlowEngine(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    frames = [
        *turn_end("I listened to her first"),
        SleepFrame(0.05),
        *second_part(),
        SleepFrame(0.05),
        *second_part("and she was happy in the end."),
        SleepFrame(0.8),
    ]
    asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.cut_offs[-1] == CutOffs(total=2, heard=0)


def test_speaking_well_after_the_reply_starts_is_a_new_answer(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from sahayak.voice import interview_processor

    monkeypatch.setattr(interview_processor, "CONTINUE_WINDOW_SECONDS", 0.1)
    engine = FakeEngine(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    frames = one_turn(BotStartedSpeakingFrame(), SleepFrame(0.3)) + second_part("My answer to the next one.")
    asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.continued == [None, None]
    assert engine.cut_offs == [CutOffs(), CutOffs()]  # a new answer, not a cut-off


def test_a_false_start_says_the_reply_that_was_kept_back() -> None:
    """The candidate made a sound while the agent was thinking, but said nothing: the reply still comes."""
    engine = SlowEngine(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    frames = [
        *turn_end("I listened to her first."),
        SleepFrame(0.05),
        VADUserStartedSpeakingFrame(),  # a cough: no words
        SleepFrame(0.3),  # the reply arrives and is kept back
        *turn_end(""),
        SleepFrame(0.2),
    ]
    down, _ = asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.heard == ["I listened to her first."]
    assert spoken(down) == ["Next question."]


def test_the_closing_message_is_never_held_back() -> None:
    engine = SlowEngine(EngineReply("Thank you, goodbye.", Phase.DONE, finished=True, agent_turn_id=7))
    frames = [
        *turn_end("That's all."),
        SleepFrame(0.05),
        VADUserStartedSpeakingFrame(),
        SleepFrame(0.4),
    ]
    down, up = asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert spoken(down) == ["Thank you, goodbye."]
    assert any(isinstance(f, EndWorkerFrame) for f in up)


def test_latency_ignores_speech_after_the_turn_ended() -> None:
    tracker = LatencyTracker()
    tracker.vad_stopped()
    tracker.turn_ended()
    tracker.transcript_received()
    first_stop, first_transcript = tracker.t_vad_stop, tracker.t_transcript
    tracker.vad_stopped()  # the candidate says something while the agent thinks
    tracker.transcript_received()
    assert (tracker.t_vad_stop, tracker.t_transcript) == (first_stop, first_transcript)
    tracker.reply_ready()
    latency = tracker.audio_started()
    assert latency is not None and latency.stt_ms is not None and latency.stt_ms >= 0


def test_a_transcript_from_before_the_turn_ended_is_not_this_turns() -> None:
    tracker = LatencyTracker()
    tracker.transcript_received()  # an earlier turn's words, arriving while this turn is open
    assert tracker.t_transcript is None
    tracker.vad_stopped()
    tracker.turn_ended()
    tracker.transcript_received()
    tracker.reply_ready()
    latency = tracker.audio_started()
    assert latency is not None and latency.stt_ms is not None and latency.stt_ms >= 0


def test_turn_detection_is_smart_by_default_and_the_timer_can_be_chosen(settings: Settings) -> None:
    from pipecat.turns.user_stop import SpeechTimeoutUserTurnStopStrategy, TurnAnalyzerUserTurnStopStrategy

    from sahayak.voice.bot import turn_stop_strategy

    smart = turn_stop_strategy(settings)
    assert isinstance(smart, TurnAnalyzerUserTurnStopStrategy)
    timer = turn_stop_strategy(settings.model_copy(update={"voice_turn_detection": "timer"}))
    assert isinstance(timer, SpeechTimeoutUserTurnStopStrategy)
    # The turn ends from the sound alone: the words are transcribed afterwards (D74).
    assert not smart.wait_for_transcript and not timer.wait_for_transcript


def test_engine_saves_cut_offs_on_the_candidate_turn(client, auth_headers, settings: Settings) -> None:  # type: ignore[no-untyped-def]
    """D77: voice answers carry their cut-off counts; text answers have none (not measured)."""
    from sahayak.db import session_factory
    from sahayak.fakes import FakeEmbedder, FakeLLM
    from sahayak.interview.engine import InterviewEngine
    from sahayak.models import Candidate
    from tests.conftest import create_candidate

    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    with session_factory()() as db:
        engine = InterviewEngine(db, FakeLLM(), FakeEmbedder(), settings)
        candidate = db.get(Candidate, candidate_id)
        engine.handle_message(candidate, "A typed answer about handling customers calmly.")
        engine.handle_message(candidate, "A spoken answer about many chats at once.", cut_offs=CutOffs(total=2, heard=1))
        answers = [turn for turn in engine.current_session(candidate).turns if turn.speaker == "candidate"]
        assert [(t.cut_offs, t.cut_offs_heard) for t in answers] == [(None, None), (2, 1)]


def test_engine_takes_back_the_last_exchange_and_handles_the_whole_answer(
    client, auth_headers, settings: Settings  # type: ignore[no-untyped-def]
) -> None:
    """The real engine and database: the first part was taken as a full answer and the interview
    moved on; taking it back and sending both parts leaves one answer, as if never cut off."""
    from sahayak.db import session_factory
    from sahayak.fakes import FakeEmbedder, FakeLLM
    from sahayak.interview.engine import InterviewEngine
    from sahayak.models import Candidate
    from tests.conftest import create_candidate

    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    first_part = "I listened to the customer carefully and calmly"
    rest = "and then I sent a replacement the same day."

    with session_factory()() as db:
        engine = InterviewEngine(db, FakeLLM(), FakeEmbedder(), settings)
        candidate = db.get(Candidate, candidate_id)
        earlier = engine.handle_message(candidate, first_part)
        assert engine.current_session(candidate).question_index == 1  # moved on to question 2

        assert engine.take_back(candidate, earlier) == first_part
        reply = engine.handle_message(candidate, f"{first_part} {rest}")
        session = engine.current_session(candidate)
        answers = [t.text for t in session.turns if t.speaker == "candidate"]
        assert answers == [f"{first_part} {rest}"]  # one answer, nothing duplicated
        assert session.question_index == 1 and session.follow_up_used == 0
        assert reply.agent_turn_id == session.turns[-1].id

        # Too late: something else happened since, so that exchange can't be taken back.
        engine.handle_message(candidate, "Another full answer about handling many customer chats.")
        assert engine.take_back(candidate, reply) is None


def test_after_an_engine_failure_continued_speech_is_not_joined_to_an_older_answer() -> None:
    class FailsOnSecondTurn(SlowEngine):
        async def reply_to(self, text: str, earlier: EngineReply | None = None, cut_offs: CutOffs = CutOffs()) -> EngineReply:
            if len(self.heard) == 1:
                self.heard.append(text)
                self.continued.append(earlier)
                raise RuntimeError("LLM down")
            return await super().reply_to(text, earlier, cut_offs)

    engine = FailsOnSecondTurn(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    frames = [
        *one_turn(BotStartedSpeakingFrame(), SleepFrame(3)),  # turn 1 answered and heard long ago
        VADUserStartedSpeakingFrame(),
        *turn_end("My second answer."),
        SleepFrame(0.05),  # the engine fails on it...
        *second_part("and more of it."),  # ...while the candidate goes on
        SleepFrame(0.3),
    ]
    asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.continued[2] is None  # not joined to turn 1's answer


# ---------- One speech-to-text request per answer (D74) ----------
def audio(seconds: float) -> InputAudioRawFrame:
    return InputAudioRawFrame(audio=b"\x01\x00" * int(16000 * seconds), sample_rate=16000, num_channels=1)


class FakeWhisper:
    """Stands in for the Whisper API: records each WAV it is sent, returns fixed words."""

    def __init__(self, *answers: str, delays: tuple[float, ...] = ()) -> None:
        self.answers, self.delays = list(answers), list(delays)
        self.requests: list[bytes] = []

    async def transcribe(self, wav: bytes) -> str:
        self.requests.append(wav)
        if self.delays:
            await asyncio.sleep(self.delays.pop(0))
        answer = self.answers.pop(0)
        if answer == "FAIL":
            raise RuntimeError("429 Too Many Requests")
        return answer


def audio_seconds(ogg: bytes) -> float:
    import io

    import av

    with av.open(io.BytesIO(ogg)) as container:
        stream = container.streams.audio[0]
        return sum(frame.samples for frame in container.decode(stream)) / stream.rate


def turns_out(frames) -> list[CandidateTurnFrame]:  # type: ignore[no-untyped-def]
    return [f for f in frames if isinstance(f, CandidateTurnFrame)]


def test_a_whole_answer_with_thinking_pauses_is_one_request() -> None:
    """The first real call: every short pause started a new request, 56 in 3 minutes (D74)."""
    whisper = FakeWhisper("So every time I speak with upset customers, I listen first.")
    frames = [
        audio(1.0),  # before the turn: only the last PRE_ROLL_SECONDS are kept
        UserStartedSpeakingFrame(),
        audio(1.0),
        VADUserStoppedSpeakingFrame(),  # a thinking pause inside the answer...
        VADUserStartedSpeakingFrame(),  # ...and the candidate goes on
        audio(1.0),
        UserStoppedSpeakingFrame(),
        SleepFrame(0.3),
    ]
    down, _ = asyncio.run(run_test(TurnTranscriber(transcribe=whisper.transcribe), frames_to_send=frames))
    assert len(whisper.requests) == 1
    assert abs(audio_seconds(whisper.requests[0]) - 2.5) < 0.05  # 0.5 s pre-roll + the 2 s answer
    assert [f.text for f in turns_out(down)] == ["So every time I speak with upset customers, I listen first."]


def test_turns_come_out_in_order_even_if_a_later_one_is_quicker() -> None:
    whisper = FakeWhisper("First answer.", "Second answer.", delays=(0.3, 0.0))
    frames = [
        UserStartedSpeakingFrame(), audio(0.5), UserStoppedSpeakingFrame(),
        UserStartedSpeakingFrame(), audio(0.5), UserStoppedSpeakingFrame(),
        SleepFrame(0.8),
    ]
    down, _ = asyncio.run(run_test(TurnTranscriber(transcribe=whisper.transcribe), frames_to_send=frames))
    assert [f.text for f in turns_out(down)] == ["First answer.", "Second answer."]


def test_a_failed_transcription_is_reported_not_lost() -> None:
    whisper = FakeWhisper("FAIL")
    frames = [UserStartedSpeakingFrame(), audio(0.5), UserStoppedSpeakingFrame(), SleepFrame(0.3)]
    down, _ = asyncio.run(run_test(TurnTranscriber(transcribe=whisper.transcribe), frames_to_send=frames))
    (turn,) = turns_out(down)
    assert turn.failed and turn.text == ""


def test_transcribed_words_survive_an_interruption() -> None:
    # The candidate speaking again interrupts, which drops queued frames: never these.
    assert CandidateTurnFrame("my answer").interruptible is False


def test_the_candidate_hears_a_request_to_repeat_when_transcription_failed() -> None:
    engine = FakeEngine(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    down, _ = asyncio.run(run_test(make_processor(engine), frames_to_send=[*turn_end("", failed=True), SleepFrame(0.1)]))
    assert engine.heard == []
    assert spoken(down) == [SORRY_DID_NOT_HEAR]


def test_going_on_while_the_first_part_is_still_being_transcribed_joins_both_parts() -> None:
    """The turn ended, the candidate went on before its words even arrived: still one answer."""
    engine = SlowEngine(EngineReply("Next question.", Phase.QUESTION, finished=False, agent_turn_id=7))
    frames = [
        VADUserStoppedSpeakingFrame(),
        UserStoppedSpeakingFrame(),  # turn 1 ends; its words are still being transcribed
        VADUserStartedSpeakingFrame(),  # the candidate goes on
        CandidateTurnFrame("I listened to her first"),  # turn 1's words arrive
        VADUserStoppedSpeakingFrame(),
        UserStoppedSpeakingFrame(),
        CandidateTurnFrame("and then I called her back."),
        SleepFrame(0.6),
    ]
    down, _ = asyncio.run(run_test(make_processor(engine), frames_to_send=frames))
    assert engine.heard == ["I listened to her first", "and then I called her back."]
    assert engine.continued[1] is engine.reply  # the first exchange is taken back and redone
    assert spoken(down) == ["Next question."]
