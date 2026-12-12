"""A custom Pipecat processor that runs the SAME interview engine as the text chat.

It sits between speech-to-text and text-to-speech:
- collects the candidate's transcripts during their turn,
- when the turn ends (a CandidateTurnEndedFrame, sent after the patient-listening wait),
  sends the text to the engine,
- pushes the engine's reply to text-to-speech,
- measures latency and ends the call after the closing message.

The engine is reached through two async functions passed in (start / reply), so this file
has no database code and can be tested without a microphone.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    DataFrame,
    EndWorkerFrame,
    Frame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from sahayak.interview.engine import EngineReply
from sahayak.voice.latency import LatencyTracker, TurnLatency

StartFunction = Callable[[], Awaitable[EngineReply]]
ReplyFunction = Callable[[str], Awaitable[EngineReply]]
SaveLatencyFunction = Callable[[int, TurnLatency], Awaitable[None]]


# Kokoro renders a whole piece of text before any of it plays, so the first piece decides how
# long the candidate waits. A first sentence longer than this is split at a comma (D56).
FIRST_CHUNK_MAX_WORDS = 10
MIN_WORDS_BEFORE_COMMA = 3


def split_sentences(text: str) -> list[str]:
    """Split a reply into sentences, so text-to-speech can start on the first one sooner."""
    return [sentence for sentence in re.split(r"(?<=[.!?])\s+", text.strip()) if sentence]


def speech_chunks(text: str) -> list[str]:
    """The pieces sent to text-to-speech: one per sentence, and a long first sentence split at a comma.

    Only the first sentence matters for waiting time: later pieces are rendered while earlier
    ones play. Splitting at a comma keeps the pause where a person would pause anyway.
    """
    sentences = split_sentences(text)
    if not sentences or len(sentences[0].split()) <= FIRST_CHUNK_MAX_WORDS:
        return sentences
    words = sentences[0].split()
    for index, word in enumerate(words[:-1]):
        if word.endswith(",") and index + 1 >= MIN_WORDS_BEFORE_COMMA:
            return [" ".join(words[: index + 1]), " ".join(words[index + 1 :]), *sentences[1:]]
    return sentences


@dataclass
class CandidateTurnEndedFrame(DataFrame):
    """Our marker: "the candidate finished their turn".

    Why not Pipecat's UserStoppedSpeakingFrame? That is a *system* frame, and system frames
    skip the queue, so it could arrive before the last transcript. This is a *data* frame,
    so it always arrives after the transcripts that were sent before it.
    """


class InterviewProcessor(FrameProcessor):
    def __init__(
        self,
        start_interview: StartFunction,
        reply_to: ReplyFunction,
        save_latency: SaveLatencyFunction,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._start_interview = start_interview
        self._reply_to = reply_to
        self._save_latency = save_latency
        self._latency = LatencyTracker()
        self._transcript_parts: list[str] = []
        self._last_agent_turn_id: int | None = None
        self._lock = asyncio.Lock()  # one candidate turn at a time
        self.finished = False  # the call is ending
        self.completed_interview = False  # the interview reached its end during this call
        self.ran_interview = False  # this call actually held (part of) the interview

    async def greet(self) -> None:
        """Start (or resume) the interview and speak the greeting. Called when the browser connects."""
        reply = await self._start_interview()
        await self._speak(reply.text)
        if reply.finished:  # e.g. "this interview is already finished": nothing to record
            await self._end_call()
            return
        self.ran_interview = True

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, TranscriptionFrame):
            # Keep the candidate's words. Never forward them: TTS would read them aloud.
            self._transcript_parts.append(frame.text.strip())
            self._latency.transcript_received()
            return
        if isinstance(frame, InterimTranscriptionFrame):
            return

        if isinstance(frame, VADUserStoppedSpeakingFrame):
            self._latency.vad_stopped()
        elif isinstance(frame, CandidateTurnEndedFrame):
            # The end-of-turn wait is over: the candidate has finished speaking.
            self._latency.turn_ended()
            text = " ".join(part for part in self._transcript_parts if part)
            self._transcript_parts = []
            if text and not self.finished:
                # Run in the background so audio and interruptions keep flowing meanwhile.
                self.create_task(self._handle_turn(text), name="interview_turn")
            return  # our own marker: nothing further down needs it
        elif isinstance(frame, BotStartedSpeakingFrame):
            await self._record_latency()

        await self.push_frame(frame, direction)

    async def _handle_turn(self, text: str) -> None:
        async with self._lock:
            try:
                reply = await self._reply_to(text)
            except Exception:
                logger.exception("Interview engine failed during a voice turn")
                await self.push_frame(
                    TTSSpeakFrame("Sorry, I had a problem there. Could you say that again?", append_to_context=False)
                )
                return
            self._latency.reply_ready()
            self._last_agent_turn_id = reply.agent_turn_id
            await self._speak(reply.text)
            if reply.finished:
                self.completed_interview = True
                await self._end_call()

    async def _speak(self, text: str) -> None:
        # Kokoro renders a whole text before playing it, so one frame per chunk means the
        # first (short) chunk plays while the next one is still being rendered.
        for chunk in speech_chunks(text):
            await self.push_frame(TTSSpeakFrame(chunk, append_to_context=False))

    async def _record_latency(self) -> None:
        latency = self._latency.audio_started()
        if latency is not None and self._last_agent_turn_id is not None:
            logger.info(
                f"Turn latency: total {latency.total_ms:.0f} ms (STT {latency.stt_ms:.0f}, "
                f"LLM {latency.llm_ms:.0f}, TTS {latency.tts_ms:.0f})"
            )
            await self._save_latency(self._last_agent_turn_id, latency)

    async def _end_call(self) -> None:
        """Hang up after the closing message has been spoken."""
        self.finished = True
        # EndWorkerFrame goes upstream to the pipeline task, which then sends an EndFrame
        # from the start of the pipeline. It reaches TTS after the closing message.
        await self.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
