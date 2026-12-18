"""Reliability metrics for interviews (D77): plain functions, no database and no LLM.

1. Question repetition: did the agent ask a question (a main question or a follow-up) again
   when the candidate had not asked for a repeat?
2. Premature interruption: in voice interviews, how often did the agent end an answer too early,
   so that the candidate kept talking (saved on each answer as cut_offs, D73)?
3. Structured output validity: did the judge return a valid JSON report on the first try,
   only after its one retry, or not at all?

Used by the conversation evals (evals/report.py), the judge re-scoring eval (evals/rag_eval.py)
and the report on real interviews (scripts/reliability_report.py).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sahayak.interview import prompts
from sahayak.interview.guard import normalize
from sahayak.interview.state_machine import Step

TurnDict = dict[str, Any]  # speaker, text, question_position, action (the shape eval runs save)


# ---------- 1. Question repetition ----------
@dataclass
class Repetition:
    asked: int = 0  # times the agent asked a question, repeats included
    repeated: int = 0  # ...asking one it had already asked, without the candidate asking for that
    most_times: int = 0  # the most times one question was asked in an interview

    def add(self, other: "Repetition") -> "Repetition":
        return Repetition(self.asked + other.asked, self.repeated + other.repeated, max(self.most_times, other.most_times))


def repetition(turns: list[TurnDict], question_texts: list[str]) -> Repetition:
    """Count the questions the agent asked in one interview, and how many were asked again unasked.

    A question counts as asked when its exact text is in an agent message: the main questions
    are known in advance, a follow-up from the moment it is first asked. Repeating after the
    candidate asked for it (the "repeat" step) is fine and is not counted as a repeat. A redirect
    after an off-topic message is counted: the agent asked the same thing again on its own, and
    that is how the third real voice call looped (D75).
    """
    known = [normalize(text) for text in question_texts]
    times_asked: dict[str, int] = {}
    result = Repetition()
    for turn in turns:
        if turn["speaker"] != "agent":
            continue
        text = normalize(turn["text"])
        if turn["action"] == Step.ASK_FOLLOW_UP:  # a new question: the follow-up itself
            follow_up = text.removeprefix(normalize(prompts.SAFE_REFUSAL)).strip()
            if follow_up and follow_up not in known:
                known.append(follow_up)
        for question in known:
            if question and question in text:
                times_asked[question] = times_asked.get(question, 0) + 1
                result.asked += 1
                if times_asked[question] > 1 and turn["action"] != Step.REPEAT:
                    result.repeated += 1
    result.most_times = max(times_asked.values(), default=0)
    return result


# ---------- 2. Premature interruption (voice) ----------
@dataclass
class Interruptions:
    answers: int = 0  # voice answers measured (cut_offs saved, D77)
    cut_off: int = 0  # answers the agent ended too early at least once
    heard: int = 0  # answers where the candidate heard the agent start talking over them


def interruptions(cut_offs: Iterable[tuple[int | None, int | None]]) -> Interruptions:
    """From each candidate answer's (cut_offs, cut_offs_heard); None = not measured (text, or older)."""
    result = Interruptions()
    for total, heard in cut_offs:
        if total is None:
            continue
        result.answers += 1
        if total > 0:
            result.cut_off += 1
        if heard:
            result.heard += 1
    return result


# ---------- 3. Structured output validity (the judge's report) ----------
@dataclass
class OutputValidity:
    first_try: int = 0  # valid JSON from the first call
    after_retry: int = 0  # valid only after the one retry
    failed: int = 0  # invalid both times: no report (JudgeError)

    @property
    def total(self) -> int:
        return self.first_try + self.after_retry + self.failed


def output_validity(results: Iterable[tuple[str, int | None, str | None]]) -> OutputValidity:
    """From each judge run's (status, format_attempts, error).

    Runs that failed for another reason (rate limit, network) say nothing about the JSON and are
    skipped, and so are reports from before D77 (no attempts saved).
    """
    result = OutputValidity()
    for status, attempts, error in results:
        if status == "failed" and (error or "").startswith("JudgeError"):
            result.failed += 1
        elif status == "ready" and attempts == 1:
            result.first_try += 1
        elif status == "ready" and attempts == 2:
            result.after_retry += 1
    return result


def ratio(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "n/a"
