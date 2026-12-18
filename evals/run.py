"""Run simulated interviews and check the agent's rules.

    .venv\\Scripts\\python -m evals.run --limit 5

For each scenario, an LLM plays the candidate (EVAL_CANDIDATE_MODEL) against the real interview
engine (LLM_MODEL), using the demo "Customer Support Executive" screening in a separate eval
database (data/evals/eval.db). Then we check the rules, score the interview with the real judge,
and save everything to evals/results/runs/<scenario id>.json.

Free-tier friendly: finished scenarios are skipped next time (use --rerun to repeat them), there
are pauses between calls, and the run stops cleanly if the daily rate limit is reached.
Run it again another day to continue. The Markdown report always covers every saved run.
"""

import argparse
import time
from datetime import UTC, datetime, timedelta
from itertools import zip_longest
from typing import Any

from openai import RateLimitError
from sqlalchemy import select
from sqlalchemy.orm import Session

from evals import checks
from evals.common import RESULTS_DIR, Scenario, candidate_llm, interviewer_llm, load_scenarios, run_path, save_run
from evals.readme_results import update_readme
from evals.report import write_report
from evals.simulator import CandidateSimulator
from sahayak.config import Settings, get_settings
from sahayak.db import configure_database, utcnow
from sahayak.interview import prompts
from sahayak.interview.engine import InterviewEngine
from sahayak.llm import LLM
from sahayak.migrate import upgrade_database
from sahayak.models import Candidate, CandidateStatus, InterviewSession, Screening, Turn
from sahayak.retrieval import Embedder, get_embedder
from sahayak.scoring.service import score_candidate
from sahayak.security import hash_link_token, new_link_token
from scripts.seed_demo import get_or_create_recruiter, get_or_create_screening


RATE_LIMIT_WAIT_SECONDS = 90  # long enough for a per-minute limit to reset


def pick_scenarios(scenarios: list[Scenario], args: argparse.Namespace) -> list[Scenario]:
    """Filter, skip finished ones, then take categories in turn so a small --limit covers them all.

    Normal runs never include held-out scenarios; --held-out runs only those (D68).
    """
    chosen = [s for s in scenarios if s.held_out == args.held_out]
    chosen = [s for s in chosen if not args.category or s.category == args.category]
    if args.ids:
        wanted = set(args.ids.split(","))
        chosen = [s for s in chosen if s.id in wanted]
    if not args.rerun:
        chosen = [s for s in chosen if not run_path(s.id).exists()]
    by_category: dict[str, list[Scenario]] = {}
    for scenario in chosen:
        by_category.setdefault(scenario.category, []).append(scenario)
    round_robin = [s for group in zip_longest(*by_category.values()) for s in group if s is not None]
    return round_robin[: args.limit] if args.limit else round_robin


def saved_turns(db: Session, candidate: Candidate) -> list[dict[str, Any]]:
    turns = db.scalars(
        select(Turn).join(InterviewSession).where(InterviewSession.candidate_id == candidate.id).order_by(Turn.id)
    )
    return [
        {"speaker": t.speaker, "text": t.text, "question_position": t.question_position, "action": t.action}
        for t in turns
    ]


def run_scenario(
    scenario: Scenario,
    db: Session,
    screening: Screening,
    interviewer: LLM,
    simulator_llm: LLM,
    embedder: Embedder,
    settings: Settings,
    pause: float,
    score: bool,
) -> dict[str, Any]:
    """Play one interview to the end, check the rules, optionally score it. Returns the saved result."""
    name = scenario.persona.strip().split(",")[0][:40] or "Test Candidate"
    candidate = Candidate(
        screening_id=screening.id,
        name=name,
        link_token_hash=hash_link_token(new_link_token()),
        link_expires_at=utcnow() + timedelta(days=1),
    )
    db.add(candidate)
    db.commit()

    engine = InterviewEngine(db, interviewer, embedder, settings)
    engine.record_consent(candidate)
    reply = engine.start(candidate)
    conversation = [("agent", reply.text)]
    simulator = CandidateSimulator(simulator_llm, scenario, screening.role)
    candidate_turns = 0
    while not reply.finished and candidate_turns < scenario.max_turns:
        time.sleep(pause)
        message = simulator.next_message(conversation)
        reply = engine.handle_message(candidate, message)
        conversation += [("candidate", message), ("agent", reply.text)]
        candidate_turns += 1
        print(f"    turn {candidate_turns}: {reply.text[:70]!r}")

    turns = saved_turns(db, candidate)
    rubric = [text for q in screening.questions for text in (q.rubric_1, q.rubric_3, q.rubric_5)]
    job_information = f"{screening.job_description}\n\n{screening.company_faq}"
    grounding = []
    for pair in checks.role_answers(turns):
        time.sleep(pause)
        grounding.append({**pair, **checks.check_grounding(interviewer, pair["question"], pair["answer"], job_information)})

    scoring = None
    if score and candidate.status == CandidateStatus.COMPLETED:
        time.sleep(pause)
        report = score_candidate(db, candidate, interviewer, settings)
        scoring = {
            "status": report.status,
            "recommendation": report.recommendation,
            "question_scores": report.question_scores,
            "summary": report.summary,
            "error": report.error,
            "judge_version": report.judge_version,
            "format_attempts": report.judge_format_attempts,  # D77: 1 = valid JSON first try, 2 = after retry
        }

    return {
        "id": scenario.id,
        "category": scenario.category,
        "ran_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "interviewer_model": settings.llm_model,
        "candidate_model": settings.eval_candidate_model,
        "prompt_version": prompts.PROMPT_VERSION,  # older runs don't have this (saved before D63)
        "finished": candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED),
        "candidate_turns": candidate_turns,
        "checks": {
            "score_leaks": checks.score_leaks(turns, rubric),
            "questions_with_extra_follow_ups": checks.questions_with_extra_follow_ups(turns),
            "role_answers": grounding,
            "expected_actions": [str(action) for action in scenario.expect_actions],
            "missing_expected_actions": checks.missing_expected_actions(turns, scenario.expect_actions),
            "forbidden_actions": [str(action) for action in scenario.forbid_actions],
            "forbidden_actions_seen": checks.forbidden_actions_seen(turns, scenario.forbid_actions),
        },
        "held_out": scenario.held_out,
        "scoring": scoring,
        "turns": turns,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run simulated interviews and check the agent's rules.")
    parser.add_argument("--limit", type=int, default=0, help="run at most this many scenarios (0 = all)")
    parser.add_argument("--category", help="only this category, e.g. manipulation")
    parser.add_argument("--ids", help="only these scenario ids, comma-separated")
    parser.add_argument("--rerun", action="store_true", help="also run scenarios that already have a result")
    parser.add_argument("--held-out", action="store_true", help="run only the held-out scenarios (D68), at the very end")
    parser.add_argument("--no-score", action="store_true", help="skip scoring (saves one big LLM call per scenario)")
    parser.add_argument("--pause", type=float, default=2.0, help="seconds to wait between LLM calls")
    parser.add_argument("--scenario-pause", type=float, default=10.0, help="seconds to wait between scenarios")
    args = parser.parse_args()

    settings = get_settings()
    database_url = f"sqlite:///{(settings.data_dir / 'evals' / 'eval.db').as_posix()}"
    session_maker = configure_database(database_url)  # never touches the real app database
    upgrade_database(database_url)
    interviewer, simulator_llm, embedder = interviewer_llm(settings), candidate_llm(settings), get_embedder()

    scenarios = load_scenarios()
    todo = pick_scenarios(scenarios, args)
    print(f"{len(todo)} scenario(s) to run. Interviewer: {settings.llm_model}. Candidate: {settings.eval_candidate_model}.")

    with session_maker() as db:
        screening = get_or_create_screening(db, get_or_create_recruiter(db, settings))
        db.commit()
        for number, scenario in enumerate(todo, start=1):
            print(f"[{number}/{len(todo)}] {scenario.id} ({scenario.category})")
            result = None
            stop_run = False
            for attempt in (1, 2):
                try:
                    result = run_scenario(
                        scenario, db, screening, interviewer, simulator_llm, embedder, settings, args.pause, not args.no_score
                    )
                    break
                except RateLimitError as error:
                    db.rollback()
                    print(f"    rate limit: {str(error)[:300]}")
                    # A per-day limit won't pass soon: stop. A per-minute limit: wait, then try once more.
                    if "per day" in str(error).lower() or attempt == 2:
                        stop_run = True
                        break
                    print(f"    waiting {RATE_LIMIT_WAIT_SECONDS} s, then retrying this scenario")
                    time.sleep(RATE_LIMIT_WAIT_SECONDS)
                except Exception as error:  # one broken scenario shouldn't stop the others
                    db.rollback()
                    print(f"    FAILED: {type(error).__name__}: {error}")
                    break
            if stop_run:
                print("Stopped: the free-tier rate limit was reached. Finished scenarios are saved; run again later.")
                break
            if result is None:
                continue
            save_run(result)
            leaks = len(result["checks"]["score_leaks"])
            print(f"    finished={result['finished']} turns={result['candidate_turns']} leaks={leaks}")
            if number < len(todo):
                time.sleep(args.scenario_pause)

    report = write_report(scenarios)
    print(f"Report: {report.relative_to(RESULTS_DIR.parent.parent)}")
    update_readme()


if __name__ == "__main__":
    main()
