"""Measures voice latency for each turn.

Timeline of one turn (all times from time.perf_counter(), a precise clock for durations):

    candidate stops talking -> VAD "stopped" (t_vad_stop)
        -> end-of-turn decision (t_turn_end)            (Smart Turn, or the longest thinking pause)
        -> the whole answer is transcribed (t_transcript)  STT time = t_transcript - t_turn_end
        -> engine finished the reply (t_reply)          LLM time    = t_reply - t_transcript
        -> first agent audio plays (t_audio)            TTS time    = t_audio - t_reply
    Total = t_audio - t_vad_stop. It also includes the end-of-turn wait (total - STT - LLM - TTS).
    Speech-to-text runs once per turn, after the turn ends (D74).

It starts at the VAD's "stopped", which comes VAD_STOP_SECONDS after the candidate really went
quiet, and ends when audio leaves the server.

Once the turn has ended, later VAD stops are ignored until the next turn: if the candidate starts
talking again while the agent is thinking, that belongs to the next turn, not this one (the first
real call showed negative and too-small numbers without this, D73). The transcript only counts
after the turn ended: one from an earlier turn arriving late is not this turn's. The voice page measures the full wait the
candidate feels, in the browser (D67, Turn.latency_browser_ms).
"""

import time
from dataclasses import dataclass


@dataclass
class TurnLatency:
    stt_ms: float | None  # None only in rows saved before D74, when it couldn't always be told
    llm_ms: float
    tts_ms: float
    total_ms: float


class LatencyTracker:
    def __init__(self) -> None:
        self._reset()

    def reset(self) -> None:
        """Forget this turn's marks (the candidate started a new turn, or kept talking)."""
        self._reset()

    @property
    def turn_closed(self) -> bool:
        return self.t_turn_end is not None

    def _reset(self) -> None:
        self.t_vad_stop: float | None = None
        self.t_transcript: float | None = None
        self.t_turn_end: float | None = None
        self.t_reply: float | None = None

    def vad_stopped(self) -> None:
        if not self.turn_closed:
            self.t_vad_stop = time.perf_counter()

    def transcript_received(self) -> None:
        if self.turn_closed and self.t_transcript is None:
            self.t_transcript = time.perf_counter()

    def turn_ended(self) -> None:
        self.t_turn_end = time.perf_counter()

    def reply_ready(self) -> None:
        self.t_reply = time.perf_counter()

    def audio_started(self) -> TurnLatency | None:
        """Call when the agent's first audio plays. Returns the turn's numbers (once)."""
        now = time.perf_counter()
        marks = (self.t_vad_stop, self.t_transcript, self.t_turn_end, self.t_reply)
        if any(mark is None for mark in marks):
            return None  # e.g. the greeting, which doesn't follow a candidate turn
        t_vad_stop, t_transcript, t_turn_end, t_reply = marks  # type: ignore[misc]
        result = TurnLatency(
            stt_ms=(t_transcript - t_turn_end) * 1000,
            llm_ms=(t_reply - t_transcript) * 1000,
            tts_ms=(now - t_reply) * 1000,
            total_ms=(now - t_vad_stop) * 1000,
        )
        self._reset()
        return result
