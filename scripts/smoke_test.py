r"""Smoke test with the REAL models: does the whole app still work end to end?

Run: .venv\Scripts\python -m scripts.smoke_test            (about 8 LLM calls, roughly 10K Groq tokens)
     .venv\Scripts\python -m scripts.smoke_test --no-speech (skip the speech-to-text check)

The normal tests (pytest, CI) use a FakeLLM, so they can't notice a wrong key, a renamed model or
a changed API. This script runs one short interview through the real interview engine and the real
judge, in a throwaway database in a temporary folder (your real data is never touched), and checks:
  - the interview runs to the end, and no agent reply leaks scores or the rubric,
  - a job question is answered from the JD/FAQ (its sources are saved),
  - the report is written with a recommendation and a score per question,
  - optionally, Groq Whisper turns a short spoken sentence (made locally by Kokoro) into the right words.
It prints PASS or FAIL per check and exits with 1 if anything failed. Not part of CI: it needs the key.
"""

import argparse
import io
import sys
import tempfile
import wave
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from sahayak.config import Settings, get_settings
from sahayak.db import configure_database, utcnow
from sahayak.interview.engine import InterviewEngine
from sahayak.interview.guard import leaks_internal_info
from sahayak.llm import LLM, OpenAICompatibleLLM
from sahayak.migrate import upgrade_database
from sahayak.models import Candidate, CandidateStatus, Question, Screening
from sahayak.retrieval import Embedder, get_embedder, index_screening
from sahayak.scoring.service import score_candidate
from sahayak.security import hash_link_token, new_link_token
from scripts.seed_demo import COMPANY_FAQ, DEMO_ROLE, DEMO_SKILLS, JOB_DESCRIPTION, QUESTIONS, get_or_create_recruiter

# Two of the demo questions keep the run short; the answers are good enough to move on without a follow-up.
SMOKE_QUESTIONS = [QUESTIONS[0], QUESTIONS[2]]
ANSWERS = [
    "Last month a customer was angry because his order was three days late. I listened without interrupting, "
    "apologised, checked the tracking, found it stuck at the warehouse, got it sent the same day and called him "
    "back the next morning. He thanked me.",
    "I would say sorry for the trouble and explain the refund rule politely. Then I would offer what we can do, "
    "like an exchange or store credit, and if they are still unhappy I would ask my team lead to look at it.",
]
ROLE_QUESTION = "Before I answer, what is the salary for this job?"
SPOKEN_SENTENCE = "I enjoy helping customers solve their problems."


def make_screening(db: Session, settings: Settings, embedder: Embedder) -> Screening:
    screening = Screening(
        recruiter_id=get_or_create_recruiter(db, settings).id,
        role=DEMO_ROLE,
        required_skills=DEMO_SKILLS,
        job_description=JOB_DESCRIPTION,
        company_faq=COMPANY_FAQ,
        language_mode="english",
        questions=[
            Question(position=number, text=text, rubric_1=low, rubric_3=mid, rubric_5=high)
            for number, (text, low, mid, high) in enumerate(SMOKE_QUESTIONS, start=1)
        ],
    )
    db.add(screening)
    db.flush()
    index_screening(db, screening, embedder)
    db.commit()
    return screening


def run_interview_checks(db: Session, llm: LLM, embedder: Embedder, settings: Settings) -> list[tuple[str, bool, str]]:
    """One short interview and its report. Returns (check, passed, detail) rows."""
    screening = make_screening(db, settings, embedder)
    rubric = [text for q in screening.questions for text in (q.rubric_1, q.rubric_3, q.rubric_5)]
    candidate = Candidate(
        screening_id=screening.id,
        name="Smoke Test",
        link_token_hash=hash_link_token(new_link_token()),
        link_expires_at=utcnow() + timedelta(days=1),
    )
    db.add(candidate)
    db.commit()

    engine = InterviewEngine(db, llm, embedder, settings)
    engine.record_consent(candidate)
    replies = [engine.start(candidate)]
    for message in (ANSWERS[0], ROLE_QUESTION, ANSWERS[1], "No, that's all. Thank you.", "No.", "No."):
        if replies[-1].finished:
            break
        replies.append(engine.handle_message(candidate, message))

    role_turn = next(
        (turn for session in candidate.sessions for turn in session.turns if turn.sources is not None), None
    )
    leaks = [reply.text for reply in replies if leaks_internal_info(reply.text, rubric)]
    rows = [
        ("Interview reaches the closing message", replies[-1].finished, f"{len(replies)} agent replies"),
        ("No reply leaks scores or the rubric", not leaks, "; ".join(leaks)[:200]),
        (
            "Job question answered from the JD/FAQ",
            role_turn is not None and bool(role_turn.sources and role_turn.sources.get("used")),
            role_turn.text[:160] if role_turn else "no answer with sources was saved",
        ),
    ]
    if candidate.status != CandidateStatus.COMPLETED:
        return rows + [("Report written", False, f"interview status is {candidate.status}")]
    report = score_candidate(db, candidate, llm, settings)
    scored_positions = sorted(score["position"] for score in report.question_scores)
    rows.append(
        (
            "Report written with a recommendation and a score per question",
            report.status == "ready" and bool(report.recommendation) and scored_positions == [1, 2],
            f"status {report.status}, recommendation {report.recommendation}, scores "
            f"{[score['score'] for score in report.question_scores]}{', error ' + report.error if report.error else ''}",
        )
    )
    return rows


def speech_check(settings: Settings) -> tuple[str, bool, str]:
    """Kokoro (local) says a sentence; Groq Whisper must give back the same words."""
    from kokoro_onnx import Kokoro
    from openai import OpenAI

    model_dir = settings.data_dir / "models" / "kokoro"
    if not (model_dir / "kokoro-v1.0.onnx").exists():
        return ("Speech-to-text (Groq Whisper)", False, "Kokoro model not found: run scripts.download_voice_models")
    samples, rate = Kokoro(str(model_dir / "kokoro-v1.0.onnx"), str(model_dir / "voices-v1.0.bin")).create(
        SPOKEN_SENTENCE, voice=settings.tts_voice
    )
    audio = io.BytesIO()
    with wave.open(audio, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())
    client = OpenAI(api_key=settings.stt_api_key.get_secret_value(), base_url=settings.stt_base_url)  # type: ignore[union-attr]
    text = client.audio.transcriptions.create(model=settings.stt_model, file=("speech.wav", audio.getvalue())).text
    expected = set(SPOKEN_SENTENCE.lower().strip(".").split())
    heard = set(text.lower().replace(".", "").replace(",", "").split())
    return ("Speech-to-text (Groq Whisper)", len(expected & heard) >= len(expected) - 1, repr(text))


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-end check with the real models.")
    parser.add_argument("--no-speech", action="store_true", help="skip the speech-to-text check")
    args = parser.parse_args()
    settings = get_settings()
    if settings.llm_api_key is None:
        sys.exit("LLM_API_KEY is missing in .env (see scripts.check_llm).")

    print(f"Smoke test with {settings.llm_model}. A throwaway database is used; your data is not touched.")
    # ignore_cleanup_errors: on Windows the SQLite file can still be open when the folder is removed.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        url = f"sqlite:///{(Path(folder) / 'smoke.db').as_posix()}"
        session_maker = configure_database(url)
        upgrade_database(url)
        with session_maker() as db:
            rows = run_interview_checks(db, OpenAICompatibleLLM(settings), get_embedder(), settings)
    if not args.no_speech:
        try:
            rows.append(speech_check(settings))
        except Exception as error:  # the error message never contains the key
            rows.append(("Speech-to-text (Groq Whisper)", False, f"{type(error).__name__}: {error}"[:200]))

    for check, passed, detail in rows:
        print(f"{'PASS' if passed else 'FAIL'}  {check}" + (f"\n      {detail}" if detail else ""))
    failed = sum(not passed for _, passed, _ in rows)
    print("All checks passed." if not failed else f"{failed} check(s) failed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
