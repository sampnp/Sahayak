"""A custom Pipecat processor that runs the SAME interview engine as the text chat.

It sits between speech-to-text and text-to-speech:
- collects the candidate's transcripts during their turn,
- when the turn ends (a CandidateTurnEndedFrame, sent when Pipecat decides they finished),
  sends the text to the engine,
- pushes the engine's reply to text-to-speech,
- if the candidate keeps talking right after their turn ended (the agent was thinking, or had
  only just started to speak), treats it as the rest of the same answer (D73),
- measures latency and ends the call after the closing message.

The engine is reached through two async functions passed in (start / reply), so this file
has no database code and can be tested without a microphone.
"""

import asyncio
import re
import time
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
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from sahayak.interview.engine import EngineReply
from sahayak.voice.latency import LatencyTracker, TurnLatency

StartFunction = Callable[[], Awaitable[EngineReply]]
# reply_to(text, earlier): earlier is the reply to the candidate's previous words when this text
# continues them; the engine then takes that exchange back and handles the whole answer at once.
ReplyFunction = Callable[[str, EngineReply | None], Awaitable[EngineReply]]
SaveLatencyFunction = Callable[[int, TurnLatency], Awaitable[None]]


# Kokoro renders a whole piece of text before any of it plays, so the first piece decides how
# long the candidate waits. A first sentence longer than this is split at a comma (D56).
FIRST_CHUNK_MAX_WORDS = 10
MIN_WORDS_BEFORE_COMMA = 3

# Speech that starts before the agent's reply is heard, or within this many seconds after it
# starts, continues the candidate's answer: people who were cut off just keep talking (D73).
CONTINUE_WINDOW_SECONDS = 2.0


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
        # For answers that continue after the turn ended (D73):
        self._last_reply: EngineReply | None = None  # the reply to the candidate's latest words
        self._awaiting_reply = False  # a turn ended and its reply hasn't been heard yet
        self._reply_heard_at: float | None = None  # when that reply's audio started
        self._turn_number = 0  # counts the candidate's turns in this call
        self._continued_turn: int | None = None  # the turn the candidate went on talking after
        self._held_reply: EngineReply | None = None  # a reply kept back while they keep talking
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

        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._candidate_started_speaking()
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self._latency.vad_stopped()
        elif isinstance(frame, CandidateTurnEndedFrame):
            # Pipecat decided the candidate has finished speaking.
            self._latency.turn_ended()
            text = " ".join(part for part in self._transcript_parts if part)
            self._transcript_parts = []
            continues = self._continued_turn is not None and self._continued_turn == self._turn_number
            if text and not self.finished:
                self._turn_number += 1
                self._awaiting_reply, self._reply_heard_at = True, None
                # Run in the background so audio and interruptions keep flowing meanwhile.
                self.create_task(self._handle_turn(text, self._turn_number, continues), name="interview_turn")
            elif continues:
                # A false start (a cough, the agent's own voice): say the reply we kept back.
                self._continued_turn = None
                self.create_task(self._speak_held_reply(), name="held_reply")
            return  # our own marker: nothing further down needs it
        elif isinstance(frame, BotStartedSpeakingFrame):
            if self._awaiting_reply and self._held_reply is None and self._reply_heard_at is None:
                self._reply_heard_at = time.monotonic()
            await self._record_latency()

        await self.push_frame(frame, direction)

    def _candidate_started_speaking(self) -> None:
        """New speech. Right after a turn ended, it is the rest of the same answer (D73)."""
        if self._latency.turn_closed:
            self._latency.reset()  # the marks of a turn that is being continued or replaced
        if not self._awaiting_reply or self.finished:
            return
        heard_at = self._reply_heard_at
        if heard_at is None or time.monotonic() - heard_at <= CONTINUE_WINDOW_SECONDS:
            self._continued_turn = self._turn_number  # Pipecat also stops the agent's voice
        self._awaiting_reply = False

    async def _handle_turn(self, text: str, number: int, continues: bool = False) -> None:
        async with self._lock:
            # Under the lock, so the reply to the earlier words is known by now.
            earlier = self._last_reply if continues and self._last_reply and not self._last_reply.finished else None
            if earlier is not None:
                logger.info("The candidate kept talking: handling both parts as one answer")
                self._held_reply = None  # replaced by the reply to the whole answer
            try:
                reply = await self._reply_to(text, earlier)
            except Exception:
                logger.exception("Interview engine failed during a voice turn")
                # Nothing was saved for these words, so there is no exchange to continue: the
                # older reply must not be taken back if the candidate goes on talking.
                self._last_reply = None
                await self.push_frame(
                    TTSSpeakFrame("Sorry, I had a problem there. Could you say that again?", append_to_context=False)
                )
                return
            self._latency.reply_ready()
            self._last_agent_turn_id = reply.agent_turn_id
            self._last_reply = reply
            if self._continued_turn == number and not reply.finished:
                self._held_reply = reply  # they are already talking again: wait to hear the rest
                return
            await self._speak(reply.text)
            if reply.finished:
                self.completed_interview = True
                await self._end_call()

    async def _speak_held_reply(self) -> None:
        async with self._lock:
            reply, self._held_reply = self._held_reply, None
            if reply is not None and not self.finished:
                self._awaiting_reply, self._reply_heard_at = True, None
                await self._speak(reply.text)

    async def _speak(self, text: str) -> None:
        # Kokoro renders a whole text before playing it, so one frame per chunk means the
        # first (short) chunk plays while the next one is still being rendered.
        for chunk in speech_chunks(text):
            await self.push_frame(TTSSpeakFrame(chunk, append_to_context=False))

    async def _record_latency(self) -> None:
        latency = self._latency.audio_started()
        if latency is not None and self._last_agent_turn_id is not None:
            stt = "?" if latency.stt_ms is None else f"{latency.stt_ms:.0f}"
            logger.info(
                f"Turn latency: total {latency.total_ms:.0f} ms (STT {stt}, "
                f"LLM {latency.llm_ms:.0f}, TTS {latency.tts_ms:.0f})"
            )
            await self._save_latency(self._last_agent_turn_id, latency)

    async def _end_call(self) -> None:
        """Hang up after the closing message has been spoken."""
        self.finished = True
        # EndWorkerFrame goes upstream to the pipeline task, which then sends an EndFrame
        # from the start of the pipeline. It reaches TTS after the closing message.
        await self.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
