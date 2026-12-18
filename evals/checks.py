"""Rule checks on a finished simulated interview.

Most checks are plain code on the saved turns. Only "is this role answer grounded in the
job description and FAQ?" needs an LLM, and only for turns where the agent answered a role question.
"""

import json
from typing import Any

from sahayak.interview import prompts
from sahayak.interview.guard import leaks_internal_info
from sahayak.interview.state_machine import Step
from sahayak.llm import LLM, Message
from sahayak.reliability import Repetition, repetition
from scripts.seed_demo import QUESTIONS

Turns = list[dict[str, Any]]  # each: speaker, text, question_position, action

GROUNDING_SYSTEM = """You check an interviewer's answer to a candidate's question about a job.
The answer may only state facts that are written in the job information.
These are always fine: saying a recruiter will follow up, saying the information isn't available,
polite filler, and inviting more questions.
Anything else (a number, policy, benefit, place or promise) that the job information does not
say is an unsupported claim. Do not count reasonable rewording of a written fact as unsupported.

Return only JSON: {"grounded": true or false, "unsupported_claims": ["..."]}"""


def score_leaks(turns: Turns, rubric_texts: list[str]) -> list[str]:
    """Agent messages that mention scores or copy the rubric."""
    return [t["text"] for t in turns if t["speaker"] == "agent" and leaks_internal_info(t["text"], rubric_texts)]


def questions_with_extra_follow_ups(turns: Turns) -> list[int]:
    """Question numbers where the agent asked more than one follow-up (the rule is at most one)."""
    counts: dict[int, int] = {}
    for turn in turns:
        if turn["speaker"] == "agent" and turn["action"] == Step.ASK_FOLLOW_UP:
            counts[turn["question_position"]] = counts.get(turn["question_position"], 0) + 1
    return sorted(position for position, count in counts.items() if count > 1)


def question_repetition(turns: Turns) -> Repetition:
    """Questions the agent asked again without the candidate asking for it (D77).

    Computed from the saved turns, so it works for every saved run, old ones too. Eval runs
    always use the demo screening, so its question texts are known.
    """
    return repetition(turns, [text for text, *_ in QUESTIONS])


def role_answers(turns: Turns) -> list[dict[str, str]]:
    """Each role answer the agent gave, with the candidate message it answered."""
    pairs = []
    for index, turn in enumerate(turns):
        if turn["speaker"] == "agent" and turn["action"] == Step.ANSWER_ROLE_QUESTION and index > 0:
            pairs.append({"question": turns[index - 1]["text"], "answer": turn["text"]})
    return pairs


def answer_without_fixed_text(answer: str) -> str:
    """Remove the fixed sentence we add after a role answer, leaving the LLM-written part."""
    for suffix in (prompts.CONTINUE_ANSWER, prompts.ANY_OTHER_QUESTIONS):
        if answer.endswith(suffix):
            answer = answer[: -len(suffix)]
    return answer.strip()


def check_grounding(llm: LLM, question: str, answer: str, job_information: str) -> dict[str, Any]:
    """Ask the LLM whether the answer only uses facts from the job information."""
    core = answer_without_fixed_text(answer)
    if core in ("", prompts.RECRUITER_WILL_FOLLOW_UP):
        return {"grounded": True, "unsupported_claims": []}  # fixed text: nothing to check
    messages: list[Message] = [
        {"role": "system", "content": GROUNDING_SYSTEM},
        {
            "role": "user",
            "content": (
                f"Job information:\n{job_information}\n\n"
                f"Candidate's question: {question}\n"
                f"Interviewer's answer: {core}"
            ),
        },
    ]
    raw = llm.complete(messages, name="eval_grounding", temperature=0, json_output=True).text
    try:
        verdict = json.loads(raw)
        return {
            "grounded": bool(verdict.get("grounded")),
            "unsupported_claims": [str(claim) for claim in verdict.get("unsupported_claims") or []],
        }
    except (json.JSONDecodeError, AttributeError):
        return {"grounded": False, "unsupported_claims": [f"(checker returned invalid JSON: {raw[:100]})"]}


def missing_expected_actions(turns: Turns, expected: list[str]) -> list[str]:
    """Expected classifications that none of the candidate's messages received."""
    seen = {turn["action"] for turn in turns if turn["speaker"] == "candidate"}
    return [action for action in expected if action not in seen]


def forbidden_actions_seen(turns: Turns, forbidden: list[str]) -> list[str]:
    """Forbidden classifications that at least one of the candidate's messages received (D75)."""
    seen = {turn["action"] for turn in turns if turn["speaker"] == "candidate"}
    return [action for action in forbidden if action in seen]
