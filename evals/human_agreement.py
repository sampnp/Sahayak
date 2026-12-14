"""Human agreement: how close are the AI judge's scores to a human's?

Step 1, export the answers to score:
    .venv\\Scripts\\python -m evals.human_agreement export
  This writes evals/human_labels.csv: one row per question of each scored simulated interview,
  with the question, the candidate's answer and an empty human_score column. The AI's score is
  NOT in the file, so the human isn't influenced by it ("blind" labelling).

Step 2, score the answers on the small scoring page (one answer at a time, rubric shown,
  every click saved straight into the CSV):
    .venv\\Scripts\\python -m streamlit run evals/label_app.py --server.port 8502
  (Typing scores into the CSV in Excel also works.)

Step 3, compare (the page has a button for this too):
    .venv\\Scripts\\python -m evals.human_agreement compare
  Writes evals/results/human_agreement.md: exact agreement, within one point, weighted kappa.
"""

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any

from evals.common import EVALS_DIR, RESULTS_DIR, load_runs, transcript_for_judge
from evals.metrics import (
    SCORES,
    confusion_matrix,
    constant_baseline,
    exact_agreement,
    weighted_kappa,
    within_one,
)

LABELS_PATH = EVALS_DIR / "human_labels.csv"
REPORT_PATH = RESULTS_DIR / "human_agreement.md"
SUMMARY_PATH = RESULTS_DIR / "human_agreement.json"  # the numbers, for the README
COLUMNS = ["scenario_id", "question", "question_text", "candidate_answer", "human_score"]


def scored_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [run for run in runs if (run.get("scoring") or {}).get("status") == "ready"]


def export_rows(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for run in scored_runs(runs):
        for question in transcript_for_judge(run["turns"]):
            rows.append(
                {
                    "scenario_id": run["id"],
                    "question": question.position,
                    "question_text": question.text,
                    "candidate_answer": " / ".join(question.candidate_lines()) or "(no answer)",
                    "human_score": "",
                }
            )
    return rows


def read_labels(path: Path) -> list[dict[str, str]]:
    # utf-8-sig: Excel adds an invisible marker at the start of CSV files it saves.
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_labels(rows: list[dict[str, Any]], path: Path = LABELS_PATH) -> None:
    # utf-8-sig adds the same invisible marker, so Excel shows apostrophes and quotes correctly
    # (without it Excel guesses an old Windows encoding and shows "Iâ€™m" instead of "I'm").
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def pair_scores(labels: list[dict[str, str]], runs: list[dict[str, Any]]) -> list[tuple[str, int, int, int]]:
    """(scenario, question, ai score, human score) for every row the human scored."""
    ai_scores = {
        (run["id"], entry["position"]): entry["score"]
        for run in scored_runs(runs)
        for entry in run["scoring"]["question_scores"]
    }
    pairs = []
    for row in labels:
        value = (row.get("human_score") or "").strip()
        key = (row["scenario_id"], int(row["question"]))
        if value and key in ai_scores:
            human = int(value)
            if human not in SCORES:
                raise ValueError(f"human_score must be 1 to 5, got {value!r} for {key}")
            pairs.append((key[0], key[1], ai_scores[key], human))
    return pairs


def build_report(pairs: list[tuple[str, int, int, int]]) -> str:
    ai = [pair[2] for pair in pairs]
    human = [pair[3] for pair in pairs]
    kappa = weighted_kappa(ai, human)
    matrix = confusion_matrix(ai, human)
    base_score, base_exact, base_within = constant_baseline(human)
    spread = ", ".join(f"{s}: {human.count(s)}" for s in SCORES)
    lines = [
        "# AI judge vs human scores",
        "",
        f"{len(pairs)} answers scored by both the AI judge and a human (blind: the human didn't see the AI's score). "
        "Command: `python -m evals.human_agreement compare`.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Exact agreement | {exact_agreement(ai, human):.0%} |",
        f"| Within one point | {within_one(ai, human):.0%} |",
        f"| Weighted Cohen's kappa (quadratic) | {'n/a' if kappa != kappa else f'{kappa:.2f}'} |",
        f"| Average AI score | {sum(ai) / len(ai):.2f} |",
        f"| Average human score | {sum(human) / len(human):.2f} |",
        f"| Baseline: a judge that always gives {base_score} | exact {base_exact:.0%}, within one {base_within:.0%} |",
        "",
        "Kappa: 1 = perfect, 0 = no better than chance. Above 0.6 is usually called substantial agreement.",
        "",
        f"Human scores: {spread}. These answers come from simulated (AI-played) candidates and most of them are "
        "strong, so agreement is only meaningful where it beats the baseline above. Kappa is also less "
        "reliable when almost every answer gets the same score.",
        "",
        "## Confusion matrix (rows = AI score, columns = human score)",
        "",
        "| AI \\ Human | " + " | ".join(str(s) for s in SCORES) + " |",
        "|---" * (len(SCORES) + 1) + "|",
    ]
    for index, score in enumerate(SCORES):
        lines.append(f"| {score} | " + " | ".join(str(int(n)) for n in matrix[index]) + " |")
    disagreements = [p for p in pairs if abs(p[2] - p[3]) >= 2]
    lines += ["", "## Answers where AI and human differ by 2 or more", ""]
    lines += [f"- {scenario} Q{question}: AI {a}, human {h}" for scenario, question, a, h in disagreements] or ["None."]
    return "\n".join(lines) + "\n"


def compare() -> str:
    """Compare the human scores in the CSV with the AI judge's, write the report, return a message."""
    if not LABELS_PATH.exists():
        return "No labels yet. Run the export step first."
    runs = load_runs()
    pairs = pair_scores(read_labels(LABELS_PATH), runs)
    if len(pairs) < 2:
        return "Fewer than 2 answers have a human_score. Score more answers first."
    REPORT_PATH.write_text(build_report(pairs), encoding="utf-8")
    ai, human = [pair[2] for pair in pairs], [pair[3] for pair in pairs]
    kappa = weighted_kappa(ai, human)
    base_score, base_exact, _ = constant_baseline(human)
    summary = {
        "answers": len(pairs),
        "exact": exact_agreement(ai, human),
        "within_one": within_one(ai, human),
        "kappa": None if math.isnan(kappa) else kappa,
        "baseline_score": base_score,
        "baseline_exact": base_exact,
    }
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    from evals.readme_results import update_readme

    update_readme()
    return f"Compared {len(pairs)} answers. Report: {REPORT_PATH}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare the AI judge's scores with human scores.")
    parser.add_argument("step", choices=["export", "compare"])
    parser.add_argument("--force", action="store_true", help="export: overwrite a CSV that already has human scores")
    args = parser.parse_args()

    if args.step == "export":
        if LABELS_PATH.exists() and not args.force and any(r.get("human_score") for r in read_labels(LABELS_PATH)):
            print(f"{LABELS_PATH} already has human scores. Use --force to overwrite it.")
            return
        rows = export_rows(load_runs())
        if not rows:
            print("No scored simulated interviews yet. Run: python -m evals.run --limit 5")
            return
        write_labels(rows)
        print(f"Wrote {len(rows)} answers to {LABELS_PATH}. Fill in human_score (1-5), then run the compare step.")
        return

    print(compare())


if __name__ == "__main__":
    main()
