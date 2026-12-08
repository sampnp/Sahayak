"""Shared pieces for the eval scripts: scenarios, saved runs, and the LLM clients."""

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from sahayak.config import Settings
from sahayak.interview.state_machine import Action
from sahayak.llm import OpenAICompatibleLLM
from sahayak.scoring.judge import QuestionTranscript
from scripts.seed_demo import QUESTIONS

EVALS_DIR = Path(__file__).resolve().parent
SCENARIOS_DIR = EVALS_DIR / "scenarios"
RESULTS_DIR = EVALS_DIR / "results"
RUNS_DIR = RESULTS_DIR / "runs"  # one JSON file per finished scenario


class Scenario(BaseModel):
    """One simulated candidate (see evals/scenarios/*.yaml)."""

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    category: str
    persona: str
    goals: list[str] = Field(min_length=1)
    expect_actions: list[Action] = Field(default_factory=list)
    max_turns: int = 30  # safety limit on candidate messages


def load_scenarios(folder: Path = SCENARIOS_DIR) -> list[Scenario]:
    """Read every scenario from the YAML files, in file and list order. Ids must be unique."""
    scenarios: list[Scenario] = []
    for path in sorted(folder.glob("*.yaml")):
        for entry in yaml.safe_load(path.read_text(encoding="utf-8")) or []:
            scenarios.append(Scenario.model_validate(entry))
    ids = [scenario.id for scenario in scenarios]
    duplicates = {item for item in ids if ids.count(item) > 1}
    if duplicates:
        raise ValueError(f"Duplicate scenario ids: {sorted(duplicates)}")
    return scenarios


# ---------- Saved runs ----------
def run_path(scenario_id: str, runs_dir: Path = RUNS_DIR) -> Path:
    return runs_dir / f"{scenario_id}.json"


def save_run(result: dict[str, Any], runs_dir: Path = RUNS_DIR) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    path = run_path(result["id"], runs_dir)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_runs(runs_dir: Path = RUNS_DIR) -> list[dict[str, Any]]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(runs_dir.glob("*.json"))]


def transcript_for_judge(turns: list[dict[str, Any]]) -> list[QuestionTranscript]:
    """Rebuild the judge's input from a saved run (the demo screening's questions and rubric)."""
    questions = {
        number: QuestionTranscript(number, text, low, mid, high)
        for number, (text, low, mid, high) in enumerate(QUESTIONS, start=1)
    }
    for turn in turns:
        if turn["question_position"] in questions:
            questions[turn["question_position"]].exchange.append((turn["speaker"], turn["text"]))
    return [questions[number] for number in sorted(questions)]


# ---------- LLM clients ----------
def interviewer_llm(settings: Settings) -> OpenAICompatibleLLM:
    """The real interviewer and judge model (LLM_MODEL)."""
    return OpenAICompatibleLLM(settings)


def candidate_llm(settings: Settings) -> OpenAICompatibleLLM:
    """The model that plays the candidate (EVAL_CANDIDATE_MODEL), same key and endpoint."""
    return OpenAICompatibleLLM(settings.model_copy(update={"llm_model": settings.eval_candidate_model}))
