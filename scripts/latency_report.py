r"""Print voice latency statistics (median and p95) from the saved turns.

Run: .venv\Scripts\python -m scripts.latency_report

Each voice reply stores: speech-to-text, LLM (interview engine), text-to-speech, and total
(from when the candidate stopped speaking to the agent's first audio). The total also
includes the patient-listening wait (VOICE_END_OF_TURN_SECONDS + VAD_STOP_SECONDS).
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
    "Total (stop speaking -> first audio)": Turn.latency_total_ms,
}


def latency_table() -> str:
    """A Markdown table of median and p95 per step (empty message if no voice turns yet)."""
    with session_factory()() as db:
        rows = db.execute(select(*COLUMNS.values()).where(Turn.latency_total_ms.is_not(None))).all()
    if not rows:
        return "No voice turns with latency yet. Do a voice interview first."
    lines = [
        f"Voice turns measured: {len(rows)}",
        "",
        "| Step | Median (ms) | p95 (ms) |",
        "|---|---|---|",
    ]
    for index, name in enumerate(COLUMNS):
        values = np.array([row[index] for row in rows], dtype=float)
        lines.append(f"| {name} | {np.median(values):.0f} | {np.percentile(values, 95):.0f} |")
    return "\n".join(lines)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    upgrade_database(current_database_url())
    print(latency_table())
