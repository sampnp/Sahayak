r"""Load the saved eval interviews as sample candidates, so the Analytics page has data.

Run: .venv\Scripts\python -m scripts.seed_samples            (add them)
     .venv\Scripts\python -m scripts.seed_samples --remove   (delete them again)

Each file in evals/results/runs/ is a full simulated interview on the demo screening
(an LLM played the candidate) with the real judge's scores. Nothing is invented and no
LLM is called. The candidates are named "Sample: <scenario>" so they are never mistaken
for real people. The evals saved no timestamps, so these don't count towards interview length.
Running it twice adds nothing new.
"""

import argparse
import json
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from sahayak.config import Settings, get_settings
from sahayak.db import current_database_url, session_factory, utcnow
from sahayak.migrate import upgrade_database
from sahayak.models import Candidate, CandidateStatus, InterviewSession, Report, Turn
from sahayak.security import hash_link_token, new_link_token
from scripts.seed_demo import get_or_create_recruiter, get_or_create_screening

RUNS_DIR = Path(__file__).resolve().parent.parent / "evals" / "results" / "runs"
NAME_PREFIX = "Sample: "


def sample_candidate(run: dict, screening_id: int) -> Candidate:
    """One finished, scored interview built from a saved eval run."""
    scoring = run["scoring"]
    scored = scoring["status"] == "ready"
    candidate = Candidate(
        screening_id=screening_id,
        name=NAME_PREFIX + run["id"].replace("_", " "),
        link_token_hash=hash_link_token(new_link_token()),
        link_expires_at=utcnow() - timedelta(days=1),  # already used: the link must not work
        status=CandidateStatus.SCORED if scored else CandidateStatus.COMPLETED,
    )
    session = InterviewSession(channel="text", state="done", question_index=0)
    session.turns = [
        Turn(speaker=turn["speaker"], text=turn["text"], question_position=turn["question_position"], action=turn["action"])
        for turn in run["turns"]
    ]
    candidate.sessions = [session]
    candidate.report = Report(
        status=scoring["status"],
        summary=scoring["summary"],
        recommendation=scoring["recommendation"],
        question_scores=scoring["question_scores"],
        error=scoring["error"],
    )
    return candidate


def add_samples(settings: Settings, runs_dir: Path = RUNS_DIR) -> int:
    """Add a sample candidate for every finished eval run that isn't loaded yet. Returns how many."""
    upgrade_database(current_database_url())
    with session_factory()() as db:
        screening = get_or_create_screening(db, get_or_create_recruiter(db, settings))
        existing = set(db.scalars(select(Candidate.name).where(Candidate.screening_id == screening.id)))
        added = 0
        for path in sorted(runs_dir.glob("*.json")):
            run = json.loads(path.read_text(encoding="utf-8"))
            candidate = sample_candidate(run, screening.id)
            if run["finished"] and candidate.name not in existing:
                db.add(candidate)
                added += 1
        db.commit()
        return added


def remove_samples() -> int:
    """Delete every sample candidate (with their transcripts and reports). Returns how many."""
    upgrade_database(current_database_url())
    with session_factory()() as db:
        samples = list(db.scalars(select(Candidate).where(Candidate.name.startswith(NAME_PREFIX))))
        for candidate in samples:
            db.delete(candidate)  # cascades to sessions, turns and report
        db.commit()
        return len(samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--remove", action="store_true", help="delete the sample candidates")
    args = parser.parse_args()
    if args.remove:
        print(f"Removed {remove_samples()} sample candidates.")
    else:
        print(f"Added {add_samples(get_settings())} sample candidates to the demo screening.")
