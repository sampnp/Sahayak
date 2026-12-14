"""The smoke test script's logic, run with the fake LLM (the real run needs a Groq key)."""

import re

from fastapi.testclient import TestClient

from sahayak.config import Settings
from sahayak.db import session_factory
from sahayak.fakes import FakeEmbedder, FakeLLM
from sahayak.llm import Message
from scripts.smoke_test import run_interview_checks


def judge_quoting_first_line(messages: list[Message]) -> dict:
    """A fake judge that quotes the candidate's first line for each question, like a good LLM would."""
    blocks = re.findall(r"Question (\d+): .*?Conversation:\n(.*?)\n\n", messages[1]["content"] + "\n\n", re.S)
    questions = []
    for position, conversation in blocks:
        line = next(line for line in conversation.splitlines() if line.startswith("Candidate: "))
        questions.append({"position": int(position), "score": 4, "quotes": [line[11:40]], "reason": "Relevant."})
    return {"questions": questions, "summary": "Relevant answers."}


def test_smoke_checks_pass_on_a_working_app(client: TestClient, settings: Settings, fake_llm: FakeLLM) -> None:
    fake_llm.judge = judge_quoting_first_line
    with session_factory()() as db:
        rows = run_interview_checks(db, fake_llm, FakeEmbedder(), settings)
    assert [passed for _, passed, _ in rows] == [True, True, True, True], rows


def test_smoke_checks_fail_when_scoring_breaks(client: TestClient, settings: Settings, fake_llm: FakeLLM) -> None:
    fake_llm.judge = lambda _messages: "not json"  # the judge returns rubbish twice: the report fails
    with session_factory()() as db:
        rows = run_interview_checks(db, fake_llm, FakeEmbedder(), settings)
    assert rows[-1][1] is False and "failed" in rows[-1][2]
