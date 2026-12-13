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
quiet, and ends when audio leaves the server. The voice page measures the full wait the
candidate feels, in the browser (D67, Turn.latency_browser_ms).
"""

import time
from dataclasses import dataclass


@dataclass
class TurnLatency:
    stt_ms: float
    llm_ms: float
    tts_ms: float
    total_ms: float


class LatencyTracker:
    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self.t_vad_stop: float | None = None
        self.t_transcript: float | None = None
        self.t_turn_end: float | None = None
        self.t_reply: float | None = None

    def vad_stopped(self) -> None:
        self.t_vad_stop = time.perf_counter()

    def transcript_received(self) -> None:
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
            stt_ms=(t_transcript - t_vad_stop) * 1000,
            llm_ms=(t_reply - t_turn_end) * 1000,
            tts_ms=(now - t_reply) * 1000,
            total_ms=(now - t_vad_stop) * 1000,
        )
        self._reset()
        return result
