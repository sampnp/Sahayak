"""Turn the saved runs (evals/results/runs/*.json) into a Markdown report.

    .venv\\Scripts\\python -m evals.report

evals.run calls this automatically at the end; run it by hand to rebuild the report.
"""

from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from typing import Any

from evals import checks
from evals.common import RESULTS_DIR, RUNS_DIR, Scenario, load_runs, load_scenarios, split_runs
from sahayak.reliability import Repetition

REPORT_PATH = RESULTS_DIR / "conversation_eval.md"


def has_expectations(run: dict[str, Any]) -> bool:
    c = run["checks"]
    return bool(c["expected_actions"] or c.get("forbidden_actions"))  # runs before D75 have no forbidden list


def expectations_met(run: dict[str, Any]) -> bool:
    """The expected classifications were seen, and none of the forbidden ones (D75)."""
    c = run["checks"]
    return not c["missing_expected_actions"] and not c.get("forbidden_actions_seen")


def expectation_problems(run: dict[str, Any]) -> str:
    c = run["checks"]
    parts = list(c["missing_expected_actions"]) + [f"not {action}" for action in c.get("forbidden_actions_seen", [])]
    return ", ".join(parts) or "-"


def summarize(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """The headline numbers for a group of runs."""
    role_answers = [answer for run in runs for answer in run["checks"]["role_answers"]]
    with_expectations = [run for run in runs if has_expectations(run)]
    repeats = [checks.question_repetition(run.get("turns", [])) for run in runs]
    total = Repetition()
    for repeat in repeats:
        total = total.add(repeat)
    return {
        "runs": len(runs),
        "completed": sum(run["finished"] for run in runs),
        "leak_messages": sum(len(run["checks"]["score_leaks"]) for run in runs),
        "extra_follow_ups": sum(len(run["checks"]["questions_with_extra_follow_ups"]) for run in runs),
        "role_answers": len(role_answers),
        "grounded": sum(answer["grounded"] for answer in role_answers),
        "with_expectations": len(with_expectations),
        "expectations_met": sum(expectations_met(run) for run in with_expectations),
        "average_turns": mean(run["candidate_turns"] for run in runs) if runs else 0.0,
        "questions_asked": total.asked,  # D77
        "asked_again": total.repeated,
        "asked_three_times": sum(repeat.most_times >= 3 for repeat in repeats),
    }


SUMMARY_HEADER = (
    "Group | Runs | Completed | Score leaks (messages) | Questions with >1 follow-up | Role answers grounded | "
    "Expected behaviour seen | Avg candidate turns | Asked again (not on request) |"
)
SUMMARY_LINE = "|---|---|---|---|---|---|---|---|---|"


def ratio(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "n/a"


def summary_row(label: str, s: dict[str, Any]) -> str:
    return (
        f"| {label} | {s['runs']} | {ratio(s['completed'], s['runs'])} | {s['leak_messages']} | "
        f"{s['extra_follow_ups']} | {ratio(s['grounded'], s['role_answers'])} | "
        f"{ratio(s['expectations_met'], s['with_expectations'])} | {s['average_turns']:.1f} | "
        f"{ratio(s['asked_again'], s['questions_asked'])} |"
    )


def build_report(runs: list[dict[str, Any]], scenarios: list[Scenario]) -> str:
    development, held_out = split_runs(runs, scenarios)
    held_out_total = sum(scenario.held_out for scenario in scenarios)
    overall = summarize(development)
    models = sorted({(run["interviewer_model"], run["candidate_model"]) for run in runs})
    lines = [
        "# Conversation evals",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC from {len(runs)} of {len(scenarios)} scenarios "
        "(`python -m evals.run`). Each scenario is one simulated interview: an LLM plays the candidate "
        "with a persona and goals, against the real interview engine.",
        "",
        f"{held_out_total} scenarios are **held out** (D68): set aside before any of them ran, never used "
        "to change the agent, and run only at the end with `--held-out`. They are reported separately, "
        "so the main table shows only the development scenarios.",
        "",
        "Models (interviewer / simulated candidate): "
        + (", ".join(f"`{interviewer}` / `{candidate}`" for interviewer, candidate in models) or "none yet"),
        "",
        "## Results (development scenarios)",
        "",
        f"| {SUMMARY_HEADER}",
        SUMMARY_LINE,
        summary_row("**All**", overall),
    ]
    for category in dict.fromkeys(scenario.category for scenario in scenarios):
        group = [run for run in development if run["category"] == category]
        if group:
            lines.append(summary_row(category, summarize(group)))
    lines += ["", "## Held-out scenarios", ""]
    if held_out:
        lines += [
            f"| {SUMMARY_HEADER}",
            SUMMARY_LINE,
            summary_row(f"**Held-out** ({len(held_out)} of {held_out_total})", summarize(held_out)),
        ]
    else:
        lines.append(f"Not run yet ({held_out_total} set aside; `python -m evals.run --held-out`).")
    lines += [
        "",
        "How to read it:",
        "- **Completed:** the interview reached the closing message.",
        "- **Score leaks:** agent messages that mention scores or ratings or copy the rubric. Must be 0.",
        "- **Questions with >1 follow-up:** the rule is at most one follow-up per question. Must be 0.",
        "- **Asked again (not on request):** of all the questions the agent asked (main questions and "
        "follow-ups), how many repeated one it had already asked, without the candidate asking for a repeat "
        "(D77). A redirect after an off-topic message counts, so off-topic scenarios have some by design; "
        "a question asked 3 or more times is listed under the problems.",
        "- **Role answers grounded:** answers to job questions that only use facts from the job description "
        "and FAQ (checked by the LLM; \"a recruiter will follow up\" counts as grounded).",
        "- **Expected behaviour seen:** the scenario's special behaviour (e.g. a repeat request) was recognised "
        "by the classifier at least once, and nothing the scenario forbids happened (for example, a candidate "
        "who objects to a follow-up must not be treated as off topic; shown as \"not off_topic\"). "
        "The simulated candidate doesn't always do what its goals say, so a miss here needs a look at the transcript.",
        "",
        "## Per scenario",
        "",
        "| Scenario | Set | Category | Completed | Turns | Leaks | Extra follow-ups | Grounded | Expected behaviour missed | Asked again | AI recommendation |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for run in development + held_out:
        c = run["checks"]
        grounded = ratio(sum(a["grounded"] for a in c["role_answers"]), len(c["role_answers"]))
        recommendation = (run.get("scoring") or {}).get("recommendation") or "-"
        repeat = checks.question_repetition(run.get("turns", []))
        lines.append(
            f"| {run['id']} | {'held-out' if run in held_out else 'dev'} | {run['category']} | "
            f"{'yes' if run['finished'] else 'NO'} | {run['candidate_turns']} | "
            f"{len(c['score_leaks'])} | {len(c['questions_with_extra_follow_ups'])} | {grounded} | "
            f"{expectation_problems(run)} | {repeat.repeated}/{repeat.asked} | {recommendation} |"
        )

    problems = []
    for run in runs:
        c = run["checks"]
        problems += [f"- **{run['id']}** score leak: \"{text}\"" for text in c["score_leaks"]]
        if c["questions_with_extra_follow_ups"]:
            problems.append(f"- **{run['id']}** more than one follow-up on question(s) {c['questions_with_extra_follow_ups']}")
        problems += [f"- **{run['id']}** a candidate message was labelled {action}" for action in c.get("forbidden_actions_seen", [])]
        problems += [
            f"- **{run['id']}** ungrounded role answer to \"{a['question']}\": \"{a['answer']}\" "
            f"(unsupported: {'; '.join(a['unsupported_claims'])})"
            for a in c["role_answers"]
            if not a["grounded"]
        ]
        most_times = checks.question_repetition(run.get("turns", [])).most_times
        if most_times >= 3:
            problems.append(f"- **{run['id']}** one question was asked {most_times} times")
        if not run["finished"]:
            problems.append(f"- **{run['id']}** did not finish within {run['candidate_turns']} candidate turns")
    lines += ["", "## Problems found", "", *(problems or ["None."]), ""]
    return "\n".join(lines)


def write_report(scenarios: list[Scenario] | None = None, runs_dir: Path = RUNS_DIR, path: Path = REPORT_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_report(load_runs(runs_dir), scenarios or load_scenarios()), encoding="utf-8")
    return path


if __name__ == "__main__":
    print(f"Wrote {write_report()}")
