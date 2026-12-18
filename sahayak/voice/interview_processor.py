"""A custom Pipecat processor that runs the SAME interview engine as the text chat.

It sits between speech-to-text and text-to-speech:
- notes when the candidate's turn ends (Pipecat's UserStoppedSpeakingFrame),
- when that turn's words arrive (one CandidateTurnFrame per turn, from transcriber.py, in the
  same order as the turns), sends them to the engine,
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

from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    EndWorkerFrame,
    Frame,
    TTSSpeakFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from sahayak.interview.engine import CutOffs, EngineReply
from sahayak.voice.latency import LatencyTracker, TurnLatency
from sahayak.voice.transcriber import CandidateTurnFrame

StartFunction = Callable[[], Awaitable[EngineReply]]
# reply_to(text, earlier, cut_offs): earlier is the reply to the candidate's previous words when
# this text continues them; the engine then takes that exchange back and handles the whole answer
# at once. cut_offs counts how often the agent ended this answer too early (D77).
ReplyFunction = Callable[[str, EngineReply | None, CutOffs], Awaitable[EngineReply]]
SaveLatencyFunction = Callable[[int, TurnLatency], Awaitable[None]]


# Kokoro renders a whole piece of text before any of it plays, so the first piece decides how
# long the candidate waits (about 0.35 s plus 0.05 s a word on this CPU). A first sentence longer
# than FIRST_CHUNK_MAX_WORDS is split at a comma (D56, D76). A long one with no usable comma is
# split before a joining word instead, where a speaker can pause naturally (D76).
FIRST_CHUNK_MAX_WORDS = 6
MIN_WORDS_BEFORE_COMMA = 2
LONG_SENTENCE_WORDS = 10
MIN_WORDS_FIRST_PIECE = 4
MIN_WORDS_LAST_PIECE = 3
JOINING_WORDS = frozenset(
    {"to", "and", "but", "or", "so", "because", "when", "where", "while", "if", "that", "which", "who",
     "about", "of", "with", "for", "from", "after", "before"}
)

# Speech that starts before the agent's reply is heard, or within this many seconds after it
# starts, continues the candidate's answer: people who were cut off just keep talking (D73).
CONTINUE_WINDOW_SECONDS = 2.0

SORRY_DID_NOT_HEAR = "Sorry, I didn't catch that. Could you say it again?"


def split_sentences(text: str) -> list[str]:
    """Split a reply into sentences, so text-to-speech can start on the first one sooner."""
    return [sentence for sentence in re.split(r"(?<=[.!?])\s+", text.strip()) if sentence]


def speech_chunks(text: str) -> list[str]:
    """The pieces sent to text-to-speech: one per sentence, with the first sentence split in two if it is long.

    Only the first piece matters for waiting time: later pieces are rendered while earlier
    ones play. The split goes where a person would pause anyway: at a comma, or else before a
    joining word such as "to" or "when".
    """
    sentences = split_sentences(text)
    if not sentences:
        return sentences
    return [*split_first_sentence(sentences[0]), *sentences[1:]]


def split_first_sentence(sentence: str) -> list[str]:
    words = sentence.split()
    if len(words) <= FIRST_CHUNK_MAX_WORDS:
        return [sentence]
    for index, word in enumerate(words[:-1]):
        if word.endswith(",") and index + 1 >= MIN_WORDS_BEFORE_COMMA:
            return [" ".join(words[: index + 1]), " ".join(words[index + 1 :])]
    if len(words) > LONG_SENTENCE_WORDS:
        for index in range(MIN_WORDS_FIRST_PIECE, len(words) - MIN_WORDS_LAST_PIECE + 1):
            joins = words[index].lower() in JOINING_WORDS
            in_number_range = words[index - 1][-1].isdigit()  # "3.2 to 4.2 lakh" stays together
            if joins and not in_number_range:
                return [" ".join(words[:index]), " ".join(words[index:])]
    return [sentence]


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
        self._last_agent_turn_id: int | None = None
        self._lock = asyncio.Lock()  # one candidate turn at a time
        # Turns are numbered 1, 2, 3... Their words arrive later, in the same order (D74).
        self._turns_ended = 0  # turns Pipecat has ended so far
        self._turns_heard = 0  # turns whose words have arrived so far
        # For answers that continue after the turn ended (D73):
        self._last_reply: EngineReply | None = None  # the reply to the candidate's latest words
        self._last_reply_turn: int | None = None  # ...and the turn it replies to
        self._awaiting_reply = False  # a turn ended and its reply hasn't been heard yet
        self._reply_heard_at: float | None = None  # when that reply's audio started
        self._continued_turn: int | None = None  # the turn the candidate went on talking after
        # For the interruption metric (D77): per continued turn, had the agent's voice started?
        self._continued_heard: dict[int, bool] = {}
        self._last_cut_offs = CutOffs()  # the cut-offs of the candidate's latest answer so far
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

        if isinstance(frame, CandidateTurnFrame):
            self._latency.transcript_received()
            self._turns_heard += 1
            self._on_candidate_turn(frame, self._turns_heard)
            return  # never forward the candidate's words: TTS would read them aloud

        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._candidate_started_speaking()
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self._latency.vad_stopped()
        elif isinstance(frame, UserStoppedSpeakingFrame):
            # Pipecat decided the candidate has finished; their words follow once transcribed.
            self._latency.turn_ended()
            self._turns_ended += 1
            self._awaiting_reply, self._reply_heard_at = True, None
        elif isinstance(frame, BotStartedSpeakingFrame):
            if self._awaiting_reply and self._held_reply is None and self._reply_heard_at is None:
                self._reply_heard_at = time.monotonic()
            await self._record_latency()

        await self.push_frame(frame, direction)

    def _on_candidate_turn(self, frame: CandidateTurnFrame, number: int) -> None:
        """The words of turn `number` have arrived."""
        if self.finished:
            return
        continues = self._continued_turn == number - 1
        if frame.text:
            # Run in the background so audio and interruptions keep flowing meanwhile.
            self.create_task(self._handle_turn(frame.text, number, continues), name="interview_turn")
        elif continues:
            # No words after the turn ended (a cough, the agent's own voice): say the reply kept back.
            self.create_task(self._speak_held_reply(number), name="held_reply")
        else:
            if number == self._turns_ended:  # no newer turn is waiting for its reply
                self._awaiting_reply = False
            if frame.failed:  # the words are lost: ask for them again rather than say nothing
                self.create_task(self._say(SORRY_DID_NOT_HEAR), name="sorry")

    def _candidate_started_speaking(self) -> None:
        """New speech. Right after a turn ended, it is the rest of the same answer (D73)."""
        if self._latency.turn_closed:
            self._latency.reset()  # the marks of a turn that is being continued or replaced
        if not self._awaiting_reply or self.finished:
            return
        heard_at = self._reply_heard_at
        if heard_at is None or time.monotonic() - heard_at <= CONTINUE_WINDOW_SECONDS:
            self._continued_turn = self._turns_ended  # Pipecat also stops the agent's voice
            self._continued_heard[self._turns_ended] = heard_at is not None
        self._awaiting_reply = False

    async def _handle_turn(self, text: str, number: int, continues: bool = False) -> None:
        async with self._lock:
            # Under the lock, so the reply to the earlier words is known by now.
            last = self._last_reply
            joinable = continues and self._last_reply_turn == number - 1 and last is not None and not last.finished
            earlier = last if joinable else None
            heard = self._continued_heard.pop(number - 1, False)
            cut_offs = CutOffs()
            if earlier is not None:
                logger.info("The candidate kept talking: handling both parts as one answer")
                self._held_reply = None  # replaced by the reply to the whole answer
                # The agent ended this answer too early once more (D77).
                cut_offs = CutOffs(self._last_cut_offs.total + 1, self._last_cut_offs.heard + (1 if heard else 0))
            try:
                reply = await self._reply_to(text, earlier, cut_offs)
            except Exception:
                logger.exception("Interview engine failed during a voice turn")
                # Nothing was saved for these words, so there is no exchange to continue: the
                # older reply must not be taken back if the candidate goes on talking.
                self._last_reply, self._last_reply_turn = None, None
                await self._say("Sorry, I had a problem there. Could you say that again?")
                return
            self._latency.reply_ready()
            self._last_agent_turn_id = reply.agent_turn_id
            self._last_reply, self._last_reply_turn = reply, number
            self._last_cut_offs = cut_offs
            if self._continued_turn == number and not reply.finished:
                self._held_reply = reply  # they are already talking again: wait to hear the rest
                return
            await self._speak(reply.text)
            if reply.finished:
                self.completed_interview = True
                await self._end_call()

    async def _speak_held_reply(self, number: int) -> None:
        async with self._lock:
            reply, self._held_reply = self._held_reply, None
            if self._last_reply_turn == number - 1:
                self._last_reply_turn = number  # it still answers the candidate's latest words
            if reply is not None and not self.finished:
                if number == self._turns_ended:
                    self._awaiting_reply, self._reply_heard_at = True, None
                await self._speak(reply.text)

    async def _say(self, text: str) -> None:
        await self.push_frame(TTSSpeakFrame(text, append_to_context=False))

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
