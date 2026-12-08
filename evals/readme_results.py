"""Keep the "Results" section of README.md in step with the saved eval results.

evals.run, evals.consistency and evals.human_agreement call update_readme() at the end, so the
README always shows the numbers from evals/results/ (between the RESULTS:START/END markers).
"""

import json
from pathlib import Path

from evals.common import EVALS_DIR, RESULTS_DIR, load_runs, load_scenarios
from evals.consistency import RAW_PATH as CONSISTENCY_RAW_PATH
from evals.consistency import summarize as summarize_consistency
from evals.report import ratio, summarize

README_PATH = EVALS_DIR.parent / "README.md"
HUMAN_AGREEMENT_JSON = RESULTS_DIR / "human_agreement.json"
START, END = "<!-- RESULTS:START -->", "<!-- RESULTS:END -->"


def results_markdown() -> str:
    runs, scenarios = load_runs(), load_scenarios()
    s = summarize(runs)
    lines = [
        f"**Conversation evals:** {s['runs']} of {len(scenarios)} simulated interviews run so far "
        "(an LLM plays the candidate against the real engine; "
        "[details](evals/results/conversation_eval.md)).",
        "",
        "| Check | Result |",
        "|---|---|",
        f"| Interviews completed | {ratio(s['completed'], s['runs'])} |",
        f"| Agent messages leaking scores or the rubric | {s['leak_messages']} |",
        f"| Questions with more than one follow-up | {s['extra_follow_ups']} |",
        f"| Answers to job questions grounded in the JD/FAQ | {ratio(s['grounded'], s['role_answers'])} |",
        f"| Scenario behaviour recognised (repeat, off-topic, vague...) | {ratio(s['expectations_met'], s['with_expectations'])} |",
        f"| Average candidate turns per interview | {s['average_turns']:.1f} |",
    ]
    if CONSISTENCY_RAW_PATH.exists():
        c = summarize_consistency(json.loads(CONSISTENCY_RAW_PATH.read_text(encoding="utf-8")))
        lines += [
            "",
            f"**Scorer consistency** (same transcripts scored repeatedly; "
            "[details](evals/results/scorer_consistency.md)): the same score in "
            f"{c['identical']:.0%} of question scores, within one point in {c['within_one']:.0%}, "
            f"the same recommendation for {c['same_recommendation']}/{c['transcripts']} transcripts.",
        ]
    if HUMAN_AGREEMENT_JSON.exists():
        h = json.loads(HUMAN_AGREEMENT_JSON.read_text(encoding="utf-8"))
        kappa = "n/a" if h["kappa"] is None else f"{h['kappa']:.2f}"
        lines += [
            "",
            f"**AI judge vs a human** ({h['answers']} answers scored blind; "
            "[details](evals/results/human_agreement.md)): exact agreement "
            f"{h['exact']:.0%}, within one point {h['within_one']:.0%}, quadratic weighted kappa {kappa}.",
        ]
    else:
        lines += ["", "**AI judge vs a human:** waiting for human labels (`python -m evals.human_agreement`)."]
    return "\n".join(lines)


def update_readme(path: Path = README_PATH) -> None:
    text = path.read_text(encoding="utf-8")
    if START not in text or END not in text:
        return  # markers removed: leave the README alone
    before, rest = text.split(START, 1)
    _, after = rest.split(END, 1)
    path.write_text(f"{before}{START}\n{results_markdown()}\n{END}{after}", encoding="utf-8")


if __name__ == "__main__":
    update_readme()
    print(f"Updated {README_PATH}")
