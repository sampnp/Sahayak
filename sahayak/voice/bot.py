"""The voice pipeline for one candidate, built with Pipecat.

    browser mic -> VAD (Silero) -> speech-to-text (Groq Whisper) -> user turn detection
      -> InterviewProcessor (our interview engine) -> text-to-speech (Kokoro, local CPU)
      -> browser speaker -> recorder

The interview engine is synchronous (SQLAlchemy + openai), so each call runs in a worker
thread with its own database session (asyncio.to_thread), keeping the audio loop responsive.
"""

import asyncio
import time

from loguru import logger
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.services.groq.stt import GroqSTTService
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.turns.user_start import VADUserTurnStartStrategy
from pipecat.turns.user_stop import (
    BaseUserTurnStopStrategy,
    SpeechTimeoutUserTurnStopStrategy,
    TurnAnalyzerUserTurnStopStrategy,
)
from pipecat.turns.user_turn_processor import UserTurnProcessor
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from sahayak.config import Settings, get_settings
from sahayak.db import session_factory
from sahayak.interview import prompts
from sahayak.interview.engine import EngineReply, InterviewCancelledError, InterviewEngine, InterviewFinishedError
from sahayak.interview.state_machine import Phase
from sahayak.llm import get_llm
from sahayak.models import Candidate, Turn
from sahayak.retrieval import get_embedder
from sahayak.scoring.service import score_candidate_in_background
from sahayak.voice.interview_processor import CandidateTurnEndedFrame, InterviewProcessor
from sahayak.voice.latency import TurnLatency
from sahayak.voice.recording import append_wav
from sahayak.voice.speech import stt_config_for

ALREADY_FINISHED = "This interview is already finished. Thank you, a recruiter will get back to you."


# ---------- Engine calls (run in a worker thread, each with its own DB session) ----------
def _start_sync(candidate_id: int) -> EngineReply:
    with session_factory()() as db:
        candidate = db.get(Candidate, candidate_id)
        if candidate is None:
            return EngineReply(ALREADY_FINISHED, Phase.DONE, finished=True)
        engine = InterviewEngine(db, get_llm(), get_embedder(), get_settings())
        try:
            return engine.start(candidate, channel="voice")
        except InterviewFinishedError:
            return EngineReply(ALREADY_FINISHED, Phase.DONE, finished=True)
        except InterviewCancelledError:
            return EngineReply(prompts.INTERVIEW_CANCELLED, Phase.DONE, finished=True)


def _reply_sync(candidate_id: int, text: str, earlier: EngineReply | None = None) -> EngineReply:
    """The engine's reply to the candidate's words.

    earlier: the reply to their previous words, when these words continue that answer (D73).
    That exchange is taken back and the whole answer is handled as one message.
    """
    with session_factory()() as db:
        candidate = db.get(Candidate, candidate_id)
        if candidate is None:
            return EngineReply(ALREADY_FINISHED, Phase.DONE, finished=True)
        engine = InterviewEngine(db, get_llm(), get_embedder(), get_settings())
        try:
            if earlier is not None:
                earlier_text = engine.take_back(candidate, earlier)
                if earlier_text:
                    text = f"{earlier_text} {text}"
            return engine.handle_message(candidate, text)
        except InterviewFinishedError:
            return EngineReply(ALREADY_FINISHED, Phase.DONE, finished=True)
        except InterviewCancelledError:  # cancelled while the call was running
            return EngineReply(prompts.INTERVIEW_CANCELLED, Phase.DONE, finished=True)


def _save_latency_sync(turn_id: int, latency: TurnLatency) -> None:
    with session_factory()() as db:
        turn = db.get(Turn, turn_id)
        if turn is not None:
            turn.latency_stt_ms = None if latency.stt_ms is None else round(latency.stt_ms, 1)
            turn.latency_llm_ms = round(latency.llm_ms, 1)
            turn.latency_tts_ms = round(latency.tts_ms, 1)
            turn.latency_total_ms = round(latency.total_ms, 1)
            db.commit()


def _save_recording_sync(candidate_id: int, audio: bytes, sample_rate: int, num_channels: int, settings: Settings) -> None:
    relative_path = f"recordings/candidate-{candidate_id}.wav"
    append_wav(settings.data_dir / relative_path, audio, sample_rate, num_channels)
    with session_factory()() as db:
        candidate = db.get(Candidate, candidate_id)
        if candidate is not None:
            candidate.recording_path = relative_path
            db.commit()


def _language_mode(candidate_id: int) -> str:
    with session_factory()() as db:
        candidate = db.get(Candidate, candidate_id)
        return candidate.screening.language_mode if candidate else "english"


def turn_stop_strategy(settings: Settings) -> BaseUserTurnStopStrategy:
    """How Pipecat decides the candidate has finished their turn (D73).

    smart: Smart Turn v3, a small model bundled with Pipecat (runs locally on the CPU, BSD-2
    licence), listens to the last few seconds of speech and predicts whether the sentence is
    finished. "...and that solved it." ends the turn quickly; "so I... like..." doesn't, and the
    agent waits up to VOICE_MAX_PAUSE_SECONDS of silence.
    timer: a fixed VOICE_END_OF_TURN_SECONDS of silence (D32).
    """
    if settings.voice_turn_detection == "timer":
        return SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=settings.voice_end_of_turn_seconds)
    analyzer = LocalSmartTurnAnalyzerV3(params=SmartTurnParams(stop_secs=settings.voice_max_pause_seconds))
    return TurnAnalyzerUserTurnStopStrategy(turn_analyzer=analyzer)


# ---------- The pipeline ----------
async def run_voice_interview(connection: SmallWebRTCConnection, candidate_id: int) -> None:
    settings = get_settings()
    stt_config = stt_config_for(await asyncio.to_thread(_language_mode, candidate_id), settings)

    transport = SmallWebRTCTransport(
        webrtc_connection=connection,
        params=TransportParams(audio_in_enabled=True, audio_out_enabled=True),
    )
    vad = VADProcessor(vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=settings.vad_stop_seconds)))
    stt = GroqSTTService(
        api_key=settings.stt_api_key.get_secret_value() if settings.stt_api_key else "",
        base_url=stt_config.base_url,
        settings=GroqSTTService.Settings(
            model=stt_config.model,
            language=Language(stt_config.language) if stt_config.language else None,
        ),
    )
    # Start of turn: the VAD hears speech (this also interrupts the agent if it is talking).
    # End of turn: see turn_stop_strategy (thinking pauses must not cut people off).
    user_turns = UserTurnProcessor(
        user_turn_strategies=UserTurnStrategies(start=[VADUserTurnStartStrategy()], stop=[turn_stop_strategy(settings)])
    )
    interview = InterviewProcessor(
        start_interview=lambda: asyncio.to_thread(_start_sync, candidate_id),
        reply_to=lambda text, earlier: asyncio.to_thread(_reply_sync, candidate_id, text, earlier),
        save_latency=lambda turn_id, latency: asyncio.to_thread(_save_latency_sync, turn_id, latency),
    )
    model_dir = settings.data_dir / "models" / "kokoro"
    # Loading Kokoro (and downloading it the first time) is slow, blocking work: do it in a
    # worker thread so other calls and API requests keep running meanwhile.
    tts = await asyncio.to_thread(
        KokoroTTSService,
        model_path=str(model_dir / "kokoro-v1.0.onnx"),  # downloaded automatically on first use
        voices_path=str(model_dir / "voices-v1.0.bin"),
        settings=KokoroTTSService.Settings(voice=settings.tts_voice),
    )
    recorder = AudioBufferProcessor()  # mono mix of candidate and agent audio

    pipeline = Pipeline([transport.input(), vad, stt, user_turns, interview, tts, transport.output(), recorder])
    task = PipelineTask(pipeline, params=PipelineParams(enable_metrics=True))

    @user_turns.event_handler("on_user_turn_stopped")
    async def on_user_turn_stopped(processor, _strategy) -> None:  # type: ignore[no-untyped-def]
        # Sent as a data frame so it arrives after this turn's transcripts (see CandidateTurnEndedFrame).
        await processor.push_frame(CandidateTurnEndedFrame())

    @transport.event_handler("on_client_connected")
    async def on_client_connected(_transport, _client) -> None:  # type: ignore[no-untyped-def]
        logger.info(f"Voice interview connected for candidate {candidate_id}")
        await recorder.start_recording()
        await interview.greet()

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(_transport, _client) -> None:  # type: ignore[no-untyped-def]
        logger.info(f"Voice interview disconnected for candidate {candidate_id}")
        await task.cancel()

    @recorder.event_handler("on_audio_data")
    async def on_audio_data(_recorder, audio: bytes, sample_rate: int, num_channels: int) -> None:  # type: ignore[no-untyped-def]
        # A call that only said "already finished" must not touch the real recording.
        if audio and interview.ran_interview:
            await asyncio.to_thread(_save_recording_sync, candidate_id, audio, sample_rate, num_channels, settings)

    started = time.monotonic()
    await PipelineRunner(handle_sigint=False).run(task)
    logger.info(f"Voice interview ended for candidate {candidate_id} after {time.monotonic() - started:.0f} s")

    if interview.completed_interview:
        # Same as the text chat: write the report in the background.
        await asyncio.to_thread(score_candidate_in_background, candidate_id, get_llm(), settings)
