r"""Print voice latency statistics (median and p95) from the saved turns.

Run: .venv\Scripts\python -m scripts.latency_report

Two kinds of numbers (D67):
- Server steps, measured by the voice pipeline: speech-to-text, LLM (interview engine),
  text-to-speech, and their total. The server total starts when the VAD decides the
  candidate stopped (VAD_STOP_SECONDS after they went quiet) and includes the
  end-of-turn wait (Smart Turn, or VOICE_END_OF_TURN_SECONDS with the timer, D73).
- Browser: measured on the candidate's voice page, from the moment their microphone went
  quiet to the moment the agent's voice could be heard. It also includes the VAD wait, the
  network and the audio buffers, so it is the delay the candidate really feels.
Each row counts its own turns: older turns have no browser number. Zero or negative values are
skipped: before D73 a candidate talking during the agent's reply could produce them.
"""

import argparse

import numpy as np
from sqlalchemy import select

from sahayak.db import current_database_url, session_factory
from sahayak.migrate import upgrade_database
from sahayak.models import Turn

COLUMNS = {
    "Speech-to-text": Turn.latency_stt_ms,
    "LLM (engine)": Turn.latency_llm_ms,
    "Text-to-speech (first audio)": Turn.latency_tts_ms,
    "Server total (VAD stop -> first audio sent)": Turn.latency_total_ms,
    "Browser (candidate quiet -> reply heard)": Turn.latency_browser_ms,
}


def latency_table() -> str:
    """A Markdown table of median and p95 per step (empty message if no voice turns yet)."""
    lines = ["| Step | Turns | Median (ms) | p95 (ms) |", "|---|---|---|---|"]
    with session_factory()() as db:
        for name, column in COLUMNS.items():
            values = np.array(db.scalars(select(column).where(column.is_not(None), column > 0)).all(), dtype=float)
            if values.size:
                lines.append(f"| {name} | {values.size} | {np.median(values):.0f} | {np.percentile(values, 95):.0f} |")
    if len(lines) == 2:
        return "No voice turns with latency yet. Do a voice interview first."
    return "\n".join(lines)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    upgrade_database(current_database_url())
    print(latency_table())
