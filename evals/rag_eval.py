"""Retrieval and evidence evals (D65): does the agent find the right facts, say "a recruiter will
follow up" when the facts aren't there, and quote only words the candidate really said?

    .venv\\Scripts\\python -m evals.rag_eval retrieval          # free: local embeddings only
    .venv\\Scripts\\python -m evals.rag_eval answers            # Groq: 2 small calls per question
    .venv\\Scripts\\python -m evals.rag_eval quotes --rescore 5 # Groq: 1 big call per transcript
    .venv\\Scripts\\python -m evals.rag_eval report             # rebuild the report only

Questions come from evals/rag_questions.json (labelled by hand for the demo screening). Each part
saves its numbers to evals/results/rag_eval.json, and every run rebuilds rag_eval.md and the README.
"""

import argparse
import json
import re
import time
from datetime import UTC, datetime
from statistics import median
from typing import Any

from openai import RateLimitError
from sqlalchemy.orm import Session

from evals import checks
from evals.common import EVALS_DIR, RESULTS_DIR, interviewer_llm, load_runs, transcript_for_judge
from sahayak.config import Settings, get_settings
from sahayak.db import configure_database
from sahayak.interview import prompts
from sahayak.interview.engine import InterviewEngine
from sahayak.llm import LLM
from sahayak.migrate import upgrade_database
from sahayak.models import Screening
from sahayak.retrieval import Embedder, get_embedder, index_screening, search_scored
from sahayak.reliability import output_validity
from sahayak.scoring.judge import JudgeError, judge_interview
from sahayak.scoring.quotes import quote_in_transcript
from scripts.seed_demo import DEMO_ROLE, DEMO_SKILLS, get_or_create_recruiter, get_or_create_screening

QUESTIONS_PATH = EVALS_DIR / "rag_questions.json"
RAW_PATH = RESULTS_DIR / "rag_eval.json"
REPORT_PATH = RESULTS_DIR / "rag_eval.md"
TOP_K = 3
THRESHOLD_MARGIN = 0.05  # how far below the weakest real match the suggested threshold sits

# "A recruiter will follow up / get back to you / confirm" in the answer = the agent did not answer.
ABSTAIN_PATTERN = re.compile(r"recruiter\b.{0,60}\b(follow(ed|s)? up|get back|confirm|share|let you know)", re.I)


# ---------- The labelled questions ----------
def load_questions() -> list[dict[str, Any]]:
    """Every labelled question, each with kind = answerable | unanswerable."""
    data = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    return [{**q, "kind": kind} for kind in ("answerable", "unanswerable") for q in data[kind]]


def demo_screening(db: Session, settings: Settings, embedder: Embedder) -> Screening:
    """The demo screening in the eval database, with its JD and FAQ indexed for search."""
    screening = get_or_create_screening(db, get_or_create_recruiter(db, settings))
    db.commit()
    index_screening(db, screening, embedder, settings.retrieval_chunk_chars)
    return screening


# ---------- Part 1: retrieval (no LLM) ----------
def retrieval_rows(db: Session, screening: Screening, embedder: Embedder) -> list[dict[str, Any]]:
    """Top-3 search for every question: best similarity, and for answerable ones where the answer ranked."""
    rows = []
    for q in load_questions():
        found = search_scored(db, screening.id, q["question"], embedder, TOP_K)
        rank = None
        if q["kind"] == "answerable":
            rank = next((i for i, chunk in enumerate(found, start=1) if chunk.text.startswith(q["source"])), None)
        rows.append(
            {
                "question": q["question"],
                "kind": q["kind"],
                "split": q["split"],
                "top_similarity": round(found[0].similarity, 3) if found else 0.0,
                "rank": rank,
                "top_text": found[0].text[:60] if found else "",
            }
        )
    return rows


def suggest_threshold(rows: list[dict[str, Any]], margin: float = THRESHOLD_MARGIN) -> float:
    """A threshold just below the weakest real match among the dev questions.

    Chosen on 'dev' questions only, so the 'test' questions can check it fairly. Below it, a
    question is too far from anything in the JD/FAQ to be answerable, so we can skip the LLM.
    """
    weakest = min(r["top_similarity"] for r in rows if r["kind"] == "answerable" and r["split"] == "dev")
    return round(weakest - margin, 2)


def summarize_retrieval(rows: list[dict[str, Any]]) -> dict[str, Any]:
    answerable = [r for r in rows if r["kind"] == "answerable"]
    threshold = suggest_threshold(rows)

    def similarity_range(kind: str) -> dict[str, float]:
        values = [r["top_similarity"] for r in rows if r["kind"] == kind]
        if not values:
            return {"min": 0.0, "median": 0.0, "max": 0.0}
        return {"min": min(values), "median": round(median(values), 3), "max": max(values)}

    def below(kind: str, split: str) -> tuple[int, int]:
        group = [r for r in rows if r["kind"] == kind and r["split"] == split]
        return sum(r["top_similarity"] < threshold for r in group), len(group)

    return {
        "answerable": len(answerable),
        "hit_at_1": sum(r["rank"] == 1 for r in answerable),
        "hit_at_3": sum(r["rank"] is not None for r in answerable),
        "similarity": {"answerable": similarity_range("answerable"), "unanswerable": similarity_range("unanswerable")},
        "suggested_threshold": threshold,
        "below_threshold": {
            f"{kind}_{split}": below(kind, split) for kind in ("answerable", "unanswerable") for split in ("dev", "test")
        },
    }


# ---------- Part 2: answers (LLM) ----------
def abstained(answer: str) -> bool:
    return bool(ABSTAIN_PATTERN.search(answer))


def judge_answer(question: dict[str, Any], answer: str, grounded: bool) -> str:
    """correct | abstained | wrong | made_up, from the label and the agent's answer."""
    if question["kind"] == "unanswerable":
        return "correct" if abstained(answer) and grounded else "made_up"
    has_fact = any(word.lower() in answer.lower() for word in question["answer_has"])
    if has_fact:
        return "correct" if grounded else "made_up"
    return "abstained" if abstained(answer) else "wrong"


def answer_rows(
    engine: InterviewEngine, screening: Screening, llm: LLM, job_information: str, pause: float
) -> list[dict[str, Any]]:
    """Ask the real answering step every question, then check the answer against the JD/FAQ."""
    rows = []
    for number, q in enumerate(load_questions(), start=1):
        result = engine.answer_role_question(screening, q["question"], q["question"])
        answer = result.text
        if result.sources["used"]:  # no LLM call below the threshold, so no pause needed
            time.sleep(pause)
        verdict = checks.check_grounding(llm, q["question"], answer, job_information)
        time.sleep(pause)
        outcome = judge_answer(q, answer, verdict["grounded"])
        print(f"  [{number}] {outcome:9} {q['question'][:50]!r} -> {answer[:70]!r}")
        rows.append(
            {
                "question": q["question"],
                "kind": q["kind"],
                "split": q["split"],
                "answer": answer,
                "llm_answered": result.sources["used"],  # False: below the similarity threshold (D66)
                "grounded": verdict["grounded"],
                "unsupported_claims": verdict["unsupported_claims"],
                "outcome": outcome,
            }
        )
    return rows


def summarize_answers(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def count(kind: str, outcome: str) -> int:
        return sum(r["kind"] == kind and r["outcome"] == outcome for r in rows)

    return {
        "answerable": sum(r["kind"] == "answerable" for r in rows),
        "answered_correctly": count("answerable", "correct"),
        "wrongly_abstained": count("answerable", "abstained"),
        "unanswerable": sum(r["kind"] == "unanswerable" for r in rows),
        "correctly_abstained": count("unanswerable", "correct"),
        "made_up": sum(r["outcome"] == "made_up" for r in rows),
        "grounded": sum(r["grounded"] for r in rows),
        "total": len(rows),
    }


# ---------- Part 3: evidence quotes ----------
def saved_quote_check(runs: list[dict[str, Any]]) -> dict[str, int]:
    """Every evidence quote in the saved reports, checked again against that interview's candidate words.

    The judge already drops quotes it can't find, so this should always be all of them; it is a
    free re-check of that guarantee over real outputs.
    """
    quotes = found = 0
    for run in runs:
        scoring = run.get("scoring") or {}
        if scoring.get("status") != "ready":
            continue
        lines = [t["text"] for t in run["turns"] if t["speaker"] == "candidate"]
        for entry in scoring["question_scores"]:
            for quote in entry["quotes"]:
                quotes += 1
                found += quote_in_transcript(quote, lines)
    return {"quotes": quotes, "found": found}


def first_try_counts(question_scores: list[dict[str, Any]]) -> dict[str, int]:
    """Add up the judge's own quote counts (saved since D65) for one scoring."""
    totals = {"proposed": 0, "invalid_first_try": 0, "removed": 0}
    for entry in question_scores:
        for key in totals:
            totals[key] += (entry.get("quote_check") or {}).get(key, 0)
    return totals


def rescore_quotes(llm: LLM, runs: list[dict[str, Any]], count: int, pause: float, max_tokens: int) -> list[dict[str, Any]]:
    """Score saved transcripts again, to count the judge's first-try mistakes.

    Two kinds: quotes that weren't the candidate's words (D65), and JSON that wasn't a valid
    report, so the judge needed its retry or failed (D77).
    """
    results = []
    scored_runs = [run for run in runs if (run.get("scoring") or {}).get("status") == "ready"]
    for run in scored_runs[:count]:
        try:
            scored = judge_interview(llm, DEMO_ROLE, DEMO_SKILLS, transcript_for_judge(run["turns"]), max_tokens=max_tokens)
        except RateLimitError:
            print("Stopped: the free-tier rate limit was reached. Results so far are saved.")
            break
        except JudgeError as error:  # no valid JSON even after the retry: that is what we measure
            print(f"  {run['id']}: no valid report ({error})")
            results.append({"id": run["id"], "proposed": 0, "invalid_first_try": 0, "removed": 0,
                            "status": "failed", "format_attempts": 2, "error": f"JudgeError: {error}"[:300]})
            time.sleep(pause)
            continue
        counts = first_try_counts(scored.question_scores)
        print(f"  {run['id']}: {counts}, JSON calls {scored.format_attempts}")
        results.append({"id": run["id"], **counts, "status": "ready", "format_attempts": scored.format_attempts})
        time.sleep(pause)
    return results


def judge_runs(raw_quotes: dict[str, Any], runs: list[dict[str, Any]]) -> list[tuple[str, int | None, str | None]]:
    """Every judge run with a recorded JSON outcome (D77): the re-scorings and the scored eval interviews."""
    results = [(r.get("status", ""), r.get("format_attempts"), r.get("error")) for r in raw_quotes.get("rescored", [])]
    for run in runs:
        scoring = run.get("scoring") or {}
        if scoring.get("format_attempts") is not None or (scoring.get("error") or "").startswith("JudgeError"):
            results.append((scoring.get("status", ""), scoring.get("format_attempts"), scoring.get("error")))
    return results


# ---------- Saving and the report ----------
def load_raw() -> dict[str, Any]:
    return json.loads(RAW_PATH.read_text(encoding="utf-8")) if RAW_PATH.exists() else {}


def save_raw(raw: dict[str, Any]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    RAW_PATH.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")


def ratio(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "n/a"


def build_report(raw: dict[str, Any]) -> str:
    lines = [
        "# Retrieval and evidence evals",
        "",
        "Command: `python -m evals.rag_eval retrieval | answers | quotes`. Questions are labelled by hand in "
        "`evals/rag_questions.json` for the demo screening: answerable ones (with the JD/FAQ piece that holds "
        "the answer) and unanswerable ones (nothing in the JD/FAQ covers them). 'dev' questions may be used to "
        "choose settings; 'test' questions only to report results.",
        "",
    ]
    if "retrieval" in raw:
        r = raw["retrieval"]
        s = summarize_retrieval(r["rows"])
        b = s["below_threshold"]
        lines += [
            "## Retrieval (local embeddings, no LLM)",
            "",
            f"Run {r['ran_at']} with `{r['embedding_model']}`, top {TOP_K}.",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Hit@1: the right JD/FAQ piece ranked first | {ratio(s['hit_at_1'], s['answerable'])} |",
            f"| Hit@3: the right piece in the top 3 | {ratio(s['hit_at_3'], s['answerable'])} |",
            f"| Best similarity, answerable questions (min / median / max) | "
            f"{s['similarity']['answerable']['min']} / {s['similarity']['answerable']['median']} / {s['similarity']['answerable']['max']} |",
            f"| Best similarity, unanswerable questions (min / median / max) | "
            f"{s['similarity']['unanswerable']['min']} / {s['similarity']['unanswerable']['median']} / {s['similarity']['unanswerable']['max']} |",
            f"| Suggested threshold (weakest dev match - {THRESHOLD_MARGIN}) | {s['suggested_threshold']} |",
            f"| Below it: answerable dev / test (would be wrongly skipped) | {b['answerable_dev'][0]}/{b['answerable_dev'][1]}, {b['answerable_test'][0]}/{b['answerable_test'][1]} |",
            f"| Below it: unanswerable dev / test (correctly skipped) | {b['unanswerable_dev'][0]}/{b['unanswerable_dev'][1]}, {b['unanswerable_test'][0]}/{b['unanswerable_test'][1]} |",
            "",
            "The two similarity ranges overlap: a question the JD/FAQ can't answer often still looks close to "
            "one piece (\"joining bonus\" is close to \"Joining: within 30 days\"). So a threshold only catches "
            "questions that are far from everything; the answering instruction must handle the rest.",
            "",
            "| Question | Kind | Split | Best similarity | Rank of the right piece |",
            "|---|---|---|---|---|",
        ]
        for row in r["rows"]:
            rank = "-" if row["kind"] == "unanswerable" else (row["rank"] or "missed")
            lines.append(f"| {row['question']} | {row['kind']} | {row['split']} | {row['top_similarity']} | {rank} |")
        lines.append("")
    for run in raw.get("answers", []):
        s = summarize_answers(run["rows"])
        lines += [
            f"## Answers: {run['label']}",
            "",
            f"Run {run['ran_at']}, model `{run['model']}`, prompts `{run['prompt_version']}`. Each question goes "
            "through the real answering step (search, then the LLM with the 'only use the job information' "
            "instruction); a second LLM call checks the answer against the JD/FAQ.",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Answerable questions answered with the right fact | {ratio(s['answered_correctly'], s['answerable'])} |",
            f"| Answerable questions wrongly sent to a recruiter | {ratio(s['wrongly_abstained'], s['answerable'])} |",
            f"| Correct abstention: unanswerable questions sent to a recruiter, nothing made up | {ratio(s['correctly_abstained'], s['unanswerable'])} |",
            f"| Answers with a made-up claim | {ratio(s['made_up'], s['total'])} |",
            "",
            "| Question | Kind | Outcome | Answer |",
            "|---|---|---|---|",
        ]
        for row in run["rows"]:
            answer = row["answer"].replace("|", "/")
            lines.append(f"| {row['question']} | {row['kind']} | {row['outcome']} | {answer} |")
        lines.append("")
    if "quotes" in raw:
        q = raw["quotes"]
        saved = q["saved"]
        totals = {key: sum(r[key] for r in q.get("rescored", [])) for key in ("proposed", "invalid_first_try", "removed")}
        validity = output_validity(judge_runs(q, load_runs()))
        lines += [
            "## Judge output: valid report and evidence quotes",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Valid JSON report on the judge's first try (D77) | {ratio(validity.first_try, validity.total)} |",
            f"| Valid only after the one retry | {ratio(validity.after_retry, validity.total)} |",
            f"| No valid report even after the retry (scoring failed) | {ratio(validity.failed, validity.total)} |",
            f"| Quotes in saved reports found word for word in the candidate's answers | {ratio(saved['found'], saved['quotes'])} |",
            f"| Judge's first-try quotes that were NOT the candidate's words | {ratio(totals['invalid_first_try'], totals['proposed'])} |",
            f"| Still wrong after the retry, so removed (never shown as evidence) | {ratio(totals['removed'], totals['proposed'])} |",
            "",
            f"First-try numbers come from re-scoring {len(q.get('rescored', []))} saved transcripts on {q.get('ran_at', '-')}. "
            "A removed quote marks that score unverified, and the suggestion becomes Review. "
            "Valid JSON means it parses and has exactly one score from 1 to 5, a reason and at most 3 quotes for "
            "every question (checked by Pydantic); it is counted over the re-scorings and the scored eval interviews "
            "since D77.",
            "",
        ]
    return "\n".join(lines)


def write_report(raw: dict[str, Any]) -> None:
    REPORT_PATH.write_text(build_report(raw), encoding="utf-8")
    from evals.readme_results import update_readme  # here, so readme_results can import this module

    update_readme()


# ---------- Command line ----------
def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval, abstention and evidence-quote evals.")
    parser.add_argument("part", choices=["retrieval", "answers", "quotes", "report"])
    parser.add_argument("--label", default="current settings", help="name for this answers run in the report")
    parser.add_argument("--rescore", type=int, default=5, help="quotes: how many saved transcripts to score again")
    parser.add_argument("--pause", type=float, default=3.0, help="seconds between LLM calls (free tier)")
    args = parser.parse_args()

    settings = get_settings()
    raw = load_raw()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if args.part in ("retrieval", "answers"):
        database_url = f"sqlite:///{(settings.data_dir / 'evals' / 'eval.db').as_posix()}"
        session_maker = configure_database(database_url)  # the eval database, never the app's
        upgrade_database(database_url)
        embedder = get_embedder()
        with session_maker() as db:
            screening = demo_screening(db, settings, embedder)
            if args.part == "retrieval":
                raw["retrieval"] = {
                    "ran_at": now,
                    "embedding_model": embedder.model_name,
                    "rows": retrieval_rows(db, screening, embedder),
                }
                print(json.dumps(summarize_retrieval(raw["retrieval"]["rows"]), indent=2))
            else:
                llm = interviewer_llm(settings)
                engine = InterviewEngine(db, llm, embedder, settings)
                job_information = f"{screening.job_description}\n\n{screening.company_faq}"
                try:
                    rows = answer_rows(engine, screening, llm, job_information, args.pause)
                except RateLimitError as error:
                    print(f"Stopped by the rate limit, nothing saved: {str(error)[:200]}")
                    return
                runs = [run for run in raw.get("answers", []) if run["label"] != args.label]
                runs.append(
                    {"label": args.label, "ran_at": now, "model": settings.llm_model,
                     "prompt_version": prompts.PROMPT_VERSION, "rows": rows}
                )
                raw["answers"] = runs
                print(json.dumps(summarize_answers(rows), indent=2))
    elif args.part == "quotes":
        runs = load_runs()
        rescored = rescore_quotes(interviewer_llm(settings), runs, args.rescore, args.pause * 5, settings.scoring_max_tokens)
        raw["quotes"] = {"ran_at": now, "saved": saved_quote_check(runs), "rescored": rescored}
        print(json.dumps(raw["quotes"], indent=2))
    save_raw(raw)
    write_report(raw)
    print(f"Report: {REPORT_PATH.relative_to(EVALS_DIR.parent)}")


if __name__ == "__main__":
    main()
