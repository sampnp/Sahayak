"""Scorer consistency: score the same transcripts several times and see how much the scores move.

    .venv\\Scripts\\python -m evals.consistency --transcripts 3 --repeats 5

Uses finished simulated interviews from evals/results/runs/ (run evals.run first). The judge runs
at temperature 0, but LLM output can still vary between calls; this measures by how much.
Each scoring is one large LLM call, so there is a pause between calls for the free tier.
"""

import argparse
import json
import time
from collections import Counter
from itertools import zip_longest
from statistics import mean, pstdev
from typing import Any

from openai import RateLimitError

from evals.common import RESULTS_DIR, interviewer_llm, load_runs, transcript_for_judge
from sahayak.config import get_settings
from sahayak.scoring.judge import judge_interview
from scripts.seed_demo import DEMO_ROLE, DEMO_SKILLS

REPORT_PATH = RESULTS_DIR / "scorer_consistency.md"
RAW_PATH = RESULTS_DIR / "scorer_consistency.json"


def average_score(run: dict[str, Any]) -> float:
    return mean(entry["score"] for entry in run["scoring"]["question_scores"])


def pick_runs(runs: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    """Scored runs, one per recommendation first (Advance, Review, Not now), lowest scores first.

    A candidate who gets 5 on everything is easy to score the same way every time, so that
    tells us little. Borderline candidates (scores of 2 to 4) are where a judge can waver.
    """
    scored = [run for run in runs if (run.get("scoring") or {}).get("status") == "ready"]
    scored.sort(key=average_score)  # most borderline (lowest) first
    by_recommendation: dict[str, list[dict[str, Any]]] = {}
    for run in scored:
        by_recommendation.setdefault(run["scoring"]["recommendation"], []).append(run)
    mixed = [run for group in zip_longest(*by_recommendation.values()) for run in group if run is not None]
    return mixed[:count]


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """results: per transcript, a list of scorings (each: scores per question, recommendation)."""
    identical, spread_ok, deviations, same_recommendation = [], [], [], []
    for result in results:
        scorings = result["scorings"]
        if len(scorings) < 2:
            continue
        for question_scores in zip(*(s["scores"] for s in scorings), strict=True):
            identical.append(len(set(question_scores)) == 1)
            spread_ok.append(max(question_scores) - min(question_scores) <= 1)
            deviations.append(pstdev(question_scores))
        recommendations = [s["recommendation"] for s in scorings]
        same_recommendation.append(len(set(recommendations)) == 1)
    return {
        "questions": len(identical),
        "identical": mean(identical) if identical else 0.0,
        "within_one": mean(spread_ok) if spread_ok else 0.0,
        "mean_std": mean(deviations) if deviations else 0.0,
        "same_recommendation": sum(same_recommendation),
        "transcripts": len(same_recommendation),
    }


def build_report(results: list[dict[str, Any]], repeats: int, model: str) -> str:
    s = summarize(results)
    lines = [
        "# Scorer consistency",
        "",
        f"The same {len(results)} interview transcripts were each scored {repeats} times by the judge "
        f"(`{model}`, temperature 0). Command: `python -m evals.consistency`.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Question scores compared | {s['questions']} |",
        f"| Same score in every repeat | {s['identical']:.0%} |",
        f"| Highest and lowest score at most 1 apart | {s['within_one']:.0%} |",
        f"| Average standard deviation of a question's score | {s['mean_std']:.2f} points |",
        f"| Same recommendation in every repeat | {s['same_recommendation']}/{s['transcripts']} transcripts |",
        "",
        "## Scores per transcript",
        "",
        "Each row is one scoring; Q1..Q6 are the question scores.",
        "",
    ]
    for result in results:
        lines += [f"### {result['id']} ({result['category']})", ""]
        scorings = result["scorings"]
        if not scorings:
            lines += ["All scorings failed.", ""]
            continue
        count = len(scorings[0]["scores"])
        lines.append("| Repeat | " + " | ".join(f"Q{i}" for i in range(1, count + 1)) + " | Recommendation | Unverified |")
        lines.append("|---" * (count + 3) + "|")
        for number, scoring in enumerate(scorings, start=1):
            scores = " | ".join(str(score) for score in scoring["scores"])
            lines.append(f"| {number} | {scores} | {scoring['recommendation']} | {scoring['unverified']} |")
        counts = Counter(s["recommendation"] for s in scorings)
        lines += ["", "Recommendations: " + ", ".join(f"{name} x{n}" for name, n in counts.most_common()), ""]
        if result["failures"]:
            lines += [f"Failed scorings: {result['failures']}", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the same transcripts several times.")
    parser.add_argument("--transcripts", type=int, default=3)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--pause", type=float, default=20.0, help="seconds between scorings (free-tier token limit)")
    args = parser.parse_args()

    settings = get_settings()
    llm = interviewer_llm(settings)
    chosen = pick_runs(load_runs(), args.transcripts)
    if not chosen:
        print("No finished simulated interviews yet. Run: python -m evals.run --limit 5")
        return

    results = []
    stopped = False
    for run in chosen:
        print(f"{run['id']}:")
        result: dict[str, Any] = {"id": run["id"], "category": run["category"], "scorings": [], "failures": 0}
        results.append(result)
        for repeat in range(1, args.repeats + 1):
            try:
                scored = judge_interview(
                    llm, DEMO_ROLE, DEMO_SKILLS, transcript_for_judge(run["turns"]), max_tokens=settings.scoring_max_tokens
                )
            except RateLimitError:
                print("Stopped: the free-tier rate limit was reached. Results so far are saved.")
                stopped = True
                break
            except Exception as error:  # invalid output twice, network...
                print(f"  repeat {repeat}: failed ({type(error).__name__})")
                result["failures"] += 1
            else:
                scores = [entry["score"] for entry in scored.question_scores]
                unverified = sum(not entry["verified"] for entry in scored.question_scores)
                result["scorings"].append({"scores": scores, "recommendation": scored.recommendation, "unverified": unverified})
                print(f"  repeat {repeat}: {scores} {scored.recommendation}")
            time.sleep(args.pause)
        if stopped:
            break

    if not any(result["scorings"] for result in results):
        print("Nothing was scored, so no report was written. Run again when the rate limit resets.")
        return
    RAW_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    REPORT_PATH.write_text(build_report(results, args.repeats, settings.llm_model), encoding="utf-8")
    print(f"Report: {REPORT_PATH}")
    from evals.readme_results import update_readme  # imported here: readme_results imports this module

    update_readme()


if __name__ == "__main__":
    main()
