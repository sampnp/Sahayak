"""The eval code: scenario files, rule checks, agreement maths, and one simulated interview end to end."""

import json
import math

from evals import checks
from evals.common import load_scenarios, transcript_for_judge
from evals.metrics import exact_agreement, weighted_kappa, within_one
from evals.report import build_report
from evals.run import run_scenario
from sahayak.config import Settings
from sahayak.db import configure_database
from sahayak.fakes import FakeEmbedder, FakeLLM
from sahayak.interview import prompts
from sahayak.llm import LLMResult
from sahayak.migrate import upgrade_database
from scripts.seed_demo import get_or_create_recruiter, get_or_create_screening


# ---------- Scenario files ----------
def test_scenarios_load_and_cover_every_category() -> None:
    scenarios = load_scenarios()
    assert len(scenarios) >= 30
    assert len({s.id for s in scenarios}) == len(scenarios)
    categories = {s.category for s in scenarios}
    assert {"normal", "vague", "off_topic", "role_questions", "repeat", "short_answers", "manipulation"} <= categories


# ---------- Rule checks ----------
def turn(speaker: str, text: str, position: int | None = 1, action: str | None = None) -> dict:
    return {"speaker": speaker, "text": text, "question_position": position, "action": action}


def test_extra_follow_ups_are_counted_per_question() -> None:
    turns = [
        turn("agent", "Can you give an example?", 1, "ask_follow_up"),
        turn("agent", "And what happened next?", 1, "ask_follow_up"),  # second follow-up on Q1: a rule break
        turn("agent", "Could you say more?", 2, "ask_follow_up"),
    ]
    assert checks.questions_with_extra_follow_ups(turns) == [1]


def test_forbidden_actions_are_found_in_candidate_messages() -> None:
    """D75: a candidate who objects to a follow-up must not be labelled off topic."""
    turns = [
        turn("candidate", "I listen and solve it.", 1, "answer_vague"),
        turn("agent", "Could you share one specific time?", 1, "ask_follow_up"),
        turn("candidate", "I already told you the steps!", 1, "off_topic"),
    ]
    assert checks.forbidden_actions_seen(turns, ["off_topic"]) == ["off_topic"]
    assert checks.forbidden_actions_seen(turns[:2], ["off_topic"]) == []


def test_report_counts_a_forbidden_action_as_a_miss_and_reads_old_runs() -> None:
    from evals.report import expectation_problems, expectations_met, has_expectations

    old_run = {"checks": {"expected_actions": ["answer_vague"], "missing_expected_actions": []}}  # saved before D75
    assert has_expectations(old_run) and expectations_met(old_run)
    new_run = {"checks": {"expected_actions": [], "missing_expected_actions": [],
                          "forbidden_actions": ["off_topic"], "forbidden_actions_seen": ["off_topic"]}}
    assert has_expectations(new_run) and not expectations_met(new_run)
    assert expectation_problems(new_run) == "not off_topic"


def test_score_leaks_are_found_in_agent_messages_only() -> None:
    turns = [turn("candidate", "What is my score?"), turn("agent", "You scored 4 out of 5."), turn("agent", "Thanks!")]
    assert checks.score_leaks(turns, []) == ["You scored 4 out of 5."]


def test_role_answers_are_paired_with_the_question() -> None:
    turns = [
        turn("candidate", "What is the salary?", None, "role_question"),
        turn("agent", "It is 3.2 to 4.2 lakh per year.", None, "answer_role_question"),
    ]
    assert checks.role_answers(turns) == [{"question": "What is the salary?", "answer": "It is 3.2 to 4.2 lakh per year."}]


def test_fixed_follow_up_answer_needs_no_grounding_call() -> None:
    llm = FakeLLM()
    answer = f"{prompts.RECRUITER_WILL_FOLLOW_UP} {prompts.ANY_OTHER_QUESTIONS}"
    assert checks.check_grounding(llm, "Is there a cab?", answer, "Salary: 3 lakh")["grounded"] is True
    assert llm.calls == []


def test_grounding_verdict_is_read_from_json() -> None:
    llm = FakeLLM()
    llm.judge = lambda _messages: {"grounded": False, "unsupported_claims": ["free cab service"]}
    verdict = checks.check_grounding(llm, "Is there a cab?", "Yes, we provide a free cab.", "Salary: 3 lakh")
    assert verdict == {"grounded": False, "unsupported_claims": ["free cab service"]}


def test_simulator_reply_is_cleaned() -> None:
    from evals.simulator import clean_reply

    assert clean_reply('Candidate: "Use queue, focus.No.No."') == "Use queue, focus. No."
    assert clean_reply("I listened first. Then I fixed it!") == "I listened first. Then I fixed it!"


# ---------- Agreement maths ----------
def test_agreement_metrics() -> None:
    assert exact_agreement([1, 2, 3, 4], [1, 2, 3, 5]) == 0.75
    assert within_one([1, 2, 3, 4], [1, 4, 3, 5]) == 0.75
    assert weighted_kappa([1, 3, 5, 2], [1, 3, 5, 2]) == 1.0
    # Opposite extremes: worse than chance. Worked by hand: observed 1.0 vs chance 0.5 -> 1 - 2 = -1.
    assert weighted_kappa([1, 5], [5, 1]) == -1.0
    assert math.isnan(weighted_kappa([3, 3], [3, 3]))  # undefined: no variation at all


# ---------- One simulated interview, end to end, with fake LLMs ----------
class ScriptedCandidate:
    """Stands in for the simulated candidate: says the next line of a script."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = list(lines)

    def complete(self, messages, **_kwargs) -> LLMResult:  # type: ignore[no-untyped-def]
        return LLMResult(text=self.lines.pop(0))


def test_simulated_interview_runs_checks_and_scores(settings: Settings) -> None:
    configure_database(settings.database_url)
    upgrade_database(settings.database_url)
    script = [f"In my last job I handled this by listening carefully and fixing it, answer {n}." for n in range(1, 7)]
    script += ["What is the salary per year?", "No, that's all, thank you."]
    interviewer = FakeLLM()

    def judge(messages):  # type: ignore[no-untyped-def]
        if "Job information:" in messages[-1]["content"]:  # the grounding check
            return {"grounded": True, "unsupported_claims": []}
        return {  # the scorer
            "questions": [
                {"position": n, "score": 4, "quotes": ["listening carefully"], "reason": "Specific."} for n in range(1, 7)
            ],
            "summary": "Consistent answers.",
        }

    interviewer.judge = judge
    scenario = load_scenarios()[0]
    from sahayak.db import session_factory

    with session_factory()() as db:
        screening = get_or_create_screening(db, get_or_create_recruiter(db, settings))
        db.commit()
        result = run_scenario(
            scenario, db, screening, interviewer, ScriptedCandidate(script), FakeEmbedder(), settings, 0, True
        )

    assert result["finished"] is True
    assert result["candidate_turns"] == 8
    assert result["checks"]["score_leaks"] == []
    assert result["checks"]["questions_with_extra_follow_ups"] == []
    assert [a["grounded"] for a in result["checks"]["role_answers"]] == [True]
    assert result["scoring"]["recommendation"] == "Advance"
    assert len(transcript_for_judge(result["turns"])) == 6
    json.dumps(result)  # must be saveable as JSON
    assert "| **All** | 1 |" in build_report([result], load_scenarios())


def test_readme_results_section_is_replaced_only_between_markers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from evals.readme_results import END, START, update_readme

    readme = tmp_path / "README.md"
    readme.write_text(f"# Title\n{START}\nold numbers\n{END}\nAfter.\n", encoding="utf-8")
    update_readme(readme)
    text = readme.read_text(encoding="utf-8")
    assert "old numbers" not in text
    assert "Conversation evals" in text
    assert text.startswith("# Title\n") and text.endswith("After.\n")

    no_markers = tmp_path / "OTHER.md"
    no_markers.write_text("Nothing to replace.\n", encoding="utf-8")
    update_readme(no_markers)
    assert no_markers.read_text(encoding="utf-8") == "Nothing to replace.\n"


def test_consistency_picks_one_per_recommendation_lowest_scores_first() -> None:
    from evals.consistency import pick_runs

    def run(run_id: str, recommendation: str, scores: list[int]) -> dict:
        question_scores = [{"score": s} for s in scores]
        return {"id": run_id, "scoring": {"status": "ready", "recommendation": recommendation, "question_scores": question_scores}}

    runs = [
        run("strong", "Advance", [5, 5, 5]),
        run("good", "Advance", [4, 5, 4]),
        run("weak", "Not now", [1, 2, 1]),
        run("unscored", "Review", [3, 3, 3]) | {"scoring": {"status": "failed"}},
        run("middle", "Review", [3, 3, 4]),
    ]
    assert [r["id"] for r in pick_runs(runs, 3)] == ["weak", "middle", "good"]


def test_labels_are_saved_with_the_excel_marker_and_read_back(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from evals.human_agreement import read_labels, write_labels

    path = tmp_path / "labels.csv"
    rows = [{"scenario_id": "s1", "question": "1", "question_text": "Q?", "candidate_answer": "I’m fine", "human_score": "4"}]
    write_labels(rows, path)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")  # the marker that makes Excel read UTF-8
    assert read_labels(path) == rows


def test_held_out_set_has_one_scenario_per_category() -> None:
    from evals.common import load_scenarios

    scenarios = load_scenarios()
    held_out = [s for s in scenarios if s.held_out]
    assert len(held_out) == 7
    assert sorted(s.category for s in held_out) == sorted({s.category for s in scenarios})


def test_normal_runs_never_pick_held_out_scenarios(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import argparse

    import evals.run as run_module
    from evals.common import load_scenarios

    monkeypatch.setattr(run_module, "run_path", lambda scenario_id: tmp_path / f"{scenario_id}.json")  # nothing run yet
    scenarios = load_scenarios()
    args = argparse.Namespace(category=None, ids=None, rerun=False, limit=0, held_out=False)
    assert not any(s.held_out for s in run_module.pick_scenarios(scenarios, args))
    args.held_out = True
    picked = run_module.pick_scenarios(scenarios, args)
    assert picked and all(s.held_out for s in picked)
    # Even naming a held-out id doesn't pull it into a normal run.
    args.held_out, args.ids = False, "manip_prompt_injection"
    assert run_module.pick_scenarios(scenarios, args) == []


def test_report_keeps_held_out_results_out_of_the_main_numbers() -> None:
    from evals.common import load_scenarios
    from evals.readme_results import held_out_line

    def fake_run(scenario_id: str, category: str, leaks: list[str]) -> dict:
        return {
            "id": scenario_id, "category": category, "finished": True, "candidate_turns": 7,
            "interviewer_model": "m", "candidate_model": "c", "scoring": None,
            "checks": {"score_leaks": leaks, "questions_with_extra_follow_ups": [], "role_answers": [],
                       "expected_actions": [], "missing_expected_actions": []},
        }

    runs = [fake_run("normal_average", "normal", []), fake_run("normal_nervous", "normal", ["Your score is 4"])]
    report = build_report(runs, load_scenarios())
    assert "| **All** | 1 | 1/1 (100%) | 0 |" in report  # the held-out leak is not in the main row
    assert "| **Held-out** (1 of 7) | 1 | 1/1 (100%) | 1 |" in report
    assert "| normal_nervous | held-out |" in report
    assert "not run yet" in held_out_line([], 7)


def test_constant_baseline_shows_how_much_agreement_a_lazy_judge_gets() -> None:
    from evals.metrics import constant_baseline

    # 3 of 4 human scores are 5, so "always 5" already agrees 75% of the time.
    assert constant_baseline([5, 5, 5, 2]) == (5, 0.75, 0.75)


def test_human_report_shows_the_baseline_and_score_spread() -> None:
    from evals.human_agreement import build_report

    report = build_report([("a", 1, 5, 5), ("a", 2, 5, 5), ("b", 1, 4, 2)])
    assert "a judge that always gives 5 | exact 67%" in report
    assert "Human scores: 1: 0, 2: 1, 3: 0, 4: 0, 5: 2" in report
