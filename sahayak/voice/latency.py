"""Measures voice latency for each turn.

Timeline of one turn (all times from time.perf_counter(), a precise clock for durations):

    candidate stops talking -> VAD "stopped" (t_vad_stop)
        -> transcript arrives (t_transcript)            STT time    = t_transcript - t_vad_stop
        -> end-of-turn wait ends (t_turn_end)
        -> engine finished the reply (t_reply)          LLM time    = t_reply - t_turn_end
        -> first agent audio plays (t_audio)            TTS time    = t_audio - t_reply
    Total = t_audio - t_vad_stop. It also includes the patient-listening wait,
    which runs at the same time as speech-to-text.

It starts at the VAD's "stopped", which comes VAD_STOP_SECONDS after the candidate really went
quiet, and ends when audio leaves the server.

Once the turn has ended, later VAD and transcript events are ignored until the next turn: if the
candidate starts talking again while the agent is thinking, those belong to the next turn, not
this one (the first real call showed negative and too-small numbers without this, D73). The voice page measures the full wait the
candidate feels, in the browser (D67, Turn.latency_browser_ms).
"""

import time
from dataclasses import dataclass


@dataclass
class TurnLatency:
    stt_ms: float | None  # None when it can't be told (the last speech gave no transcript)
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
        if not self.turn_closed:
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
            # The last bit of speech may give no transcript (a cough, a breath): then the newest
            # transcript is older than the VAD stop and the speech-to-text time is unknown.
            stt_ms=(t_transcript - t_vad_stop) * 1000 if t_transcript >= t_vad_stop else None,
            llm_ms=(t_reply - t_turn_end) * 1000,
            tts_ms=(now - t_reply) * 1000,
            total_ms=(now - t_vad_stop) * 1000,
        )
        self._reset()
        return result
