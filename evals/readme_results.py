"""Keep the "Results" section of README.md in step with the saved eval results.

evals.run, evals.consistency and evals.human_agreement call update_readme() at the end, so the
README always shows the numbers from evals/results/ (between the RESULTS:START/END markers).
"""

import json
from pathlib import Path

from evals.common import EVALS_DIR, RESULTS_DIR, load_runs, load_scenarios, split_runs
from evals.consistency import RAW_PATH as CONSISTENCY_RAW_PATH
from evals.consistency import summarize as summarize_consistency
from evals.report import ratio, summarize
from sahayak.reliability import output_validity

README_PATH = EVALS_DIR.parent / "README.md"
HUMAN_AGREEMENT_JSON = RESULTS_DIR / "human_agreement.json"
START, END = "<!-- RESULTS:START -->", "<!-- RESULTS:END -->"


def results_markdown() -> str:
    runs, scenarios = load_runs(), load_scenarios()
    development, held_out = split_runs(runs, scenarios)
    held_out_total = sum(scenario.held_out for scenario in scenarios)
    s = summarize(development)
    lines = [
        f"**Conversation evals:** {s['runs']} of {len(scenarios) - held_out_total} development interviews run so far "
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
        f"| Questions asked again without the candidate asking (D77) | {ratio(s['asked_again'], s['questions_asked'])} |",
        "",
        held_out_line(held_out, held_out_total),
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
    lines += rag_lines()
    if HUMAN_AGREEMENT_JSON.exists():
        h = json.loads(HUMAN_AGREEMENT_JSON.read_text(encoding="utf-8"))
        kappa = "n/a" if h["kappa"] is None else f"{h['kappa']:.2f}"
        lines += [
            "",
            f"**AI judge vs a human** ({h['answers']} answers scored blind; "
            "[details](evals/results/human_agreement.md)): exact agreement "
            f"{h['exact']:.0%}, within one point {h['within_one']:.0%}, quadratic weighted kappa {kappa}.",
        ]
        if "baseline_exact" in h:
            lines[-1] += (
                f" For comparison, a judge that always gave {h['baseline_score']} would agree exactly "
                f"{h['baseline_exact']:.0%} of the time (most of these simulated answers are strong)."
            )
    else:
        lines += ["", "**AI judge vs a human:** waiting for human labels (`python -m evals.human_agreement`)."]
    return "\n".join(lines)


def held_out_line(held_out: list[dict], total: int) -> str:
    """One line for the held-out scenarios (D68): set aside, never used to tune the agent."""
    if not held_out:
        return (
            f"**Held-out set:** {total} scenarios (one per category) set aside and not run yet "
            "(`python -m evals.run --held-out`)."
        )
    h = summarize(held_out)
    return (
        f"**Held-out set** ({h['runs']} of {total} scenarios chosen before any ran, never used to tune the agent): "
        f"completed {ratio(h['completed'], h['runs'])}, score leaks {h['leak_messages']}, "
        f"questions with more than one follow-up {h['extra_follow_ups']}, "
        f"job answers grounded {ratio(h['grounded'], h['role_answers'])}, "
        f"behaviour recognised {ratio(h['expectations_met'], h['with_expectations'])}, "
        f"questions asked again unasked {ratio(h['asked_again'], h['questions_asked'])}."
    )


def rag_lines() -> list[str]:
    """Retrieval, abstention and evidence-quote numbers (evals.rag_eval), if they have been run."""
    from evals import rag_eval  # imported here: rag_eval imports this module too

    raw = rag_eval.load_raw()
    lines: list[str] = []
    if "retrieval" in raw:
        s = rag_eval.summarize_retrieval(raw["retrieval"]["rows"])
        lines += [
            "",
            f"**Retrieval** ({s['answerable']} labelled job questions; "
            "[details](evals/results/rag_eval.md)): the right JD/FAQ piece is in the top 3 for "
            f"{rag_eval.ratio(s['hit_at_3'], s['answerable'])} (Hit@3), first for {rag_eval.ratio(s['hit_at_1'], s['answerable'])}.",
        ]
    if raw.get("answers"):
        latest = raw["answers"][-1]
        a = rag_eval.summarize_answers(latest["rows"])
        lines += [
            "",
            f"**Answers to job questions** ({latest['label']}): right fact for "
            f"{rag_eval.ratio(a['answered_correctly'], a['answerable'])} answerable questions; correct abstention "
            f"(\"a recruiter will follow up\", nothing made up) for {rag_eval.ratio(a['correctly_abstained'], a['unanswerable'])} "
            f"unanswerable ones; answers with a made-up claim: {rag_eval.ratio(a['made_up'], a['total'])}.",
        ]
    if "quotes" in raw:
        q = raw["quotes"]
        proposed = sum(r["proposed"] for r in q.get("rescored", []))
        invalid = sum(r["invalid_first_try"] for r in q.get("rescored", []))
        removed = sum(r["removed"] for r in q.get("rescored", []))
        lines += [
            "",
            f"**Evidence quotes:** {rag_eval.ratio(q['saved']['found'], q['saved']['quotes'])} of the quotes in saved "
            f"reports are the candidate's exact words; on its first try the judge got {rag_eval.ratio(invalid, proposed)} "
            f"wrong, all caught by the code check; after one retry, {removed} still wrong and removed.",
        ]
        validity = output_validity(rag_eval.judge_runs(q, load_runs()))
        if validity.total:
            lines[-1] += (
                f" **Judge output validity** (D77): a valid JSON report on the first try in "
                f"{rag_eval.ratio(validity.first_try, validity.total)} of judge runs, after the retry in "
                f"{validity.after_retry}, no valid report in {validity.failed}."
            )
    return lines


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
