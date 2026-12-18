"""LLM-as-judge: validation, retries, the quote checker and the recommendation."""

import re

import pytest
from fastapi.testclient import TestClient

from sahayak.fakes import FakeLLM
from sahayak.llm import Message
from sahayak.scoring.judge import JudgeError, QuestionTranscript, judge_interview, recommend
from sahayak.scoring.quotes import quote_in_transcript
from tests.conftest import create_candidate

ANSWER = "I calmed the customer down, checked the order and refunded the delivery fee."


def make_questions(count: int = 2) -> list[QuestionTranscript]:
    return [
        QuestionTranscript(
            position=n,
            text=f"Question {n}?",
            rubric_1="No example.",
            rubric_3="General example.",
            rubric_5="Specific example.",
            exchange=[("agent", f"Question {n}?"), ("candidate", ANSWER)],
        )
        for n in range(1, count + 1)
    ]


def judgement(quote: str, score: int = 4, count: int = 2) -> dict:
    return {
        "questions": [
            {"position": n, "score": score, "quotes": [quote], "reason": "Clear example."}
            for n in range(1, count + 1)
        ],
        "summary": "Gave clear examples.",
    }


# ---------- Quote checker ----------
def test_quote_check_ignores_case_spaces_and_curly_quotes() -> None:
    lines = ["I  Calmed the customer down, and I didn't panic."]
    assert quote_in_transcript("i calmed the customer   down", lines)
    assert quote_in_transcript("“I didn’t panic.”", lines)
    assert not quote_in_transcript("I refunded the money", lines)
    assert not quote_in_transcript("I", lines)  # too short to be evidence


def test_quote_check_treats_hyphen_and_dash_variants_as_the_same() -> None:
    # Found by the scorer-consistency eval: the answer had a non-breaking hyphen, the judge's quote a
    # normal one, so a correct quote failed and a good score was marked unverified.
    non_breaking_hyphen, em_dash = chr(0x2011), chr(0x2014)
    answer = f"I value empathy and proactive problem{non_breaking_hyphen}solving {em_dash} always."
    assert quote_in_transcript("proactive problem-solving", [answer])
    assert quote_in_transcript("problem-solving - always", [answer])


# ---------- Recommendation (decided by code) ----------
@pytest.mark.parametrize(
    ("scores", "verified", "expected"),
    [
        ([4, 4, 5], True, "Advance"),
        ([5, 5, 2], True, "Review"),  # one weak answer: a human should look
        ([1, 2, 2], True, "Not now"),
        ([3, 3, 3], True, "Review"),
        ([5, 5, 5], False, "Review"),  # unverified evidence never gives a firm suggestion
    ],
)
def test_recommendation(scores: list[int], verified: bool, expected: str) -> None:
    assert recommend(scores, verified) == expected


# ---------- Judge ----------
def test_valid_judgement_is_verified() -> None:
    llm = FakeLLM()
    llm.judge = lambda _messages: judgement("refunded the delivery fee")
    result = judge_interview(llm, "Support", [], make_questions())
    assert [entry["verified"] for entry in result.question_scores] == [True, True]
    assert result.recommendation == "Advance"
    assert result.format_attempts == 1  # valid JSON on the first try (D77)
    assert all(call["temperature"] == 0 for call in llm.calls)


def test_invalid_output_is_retried_once() -> None:
    answers = iter(["this is not json", judgement("refunded the delivery fee")])
    llm = FakeLLM()
    llm.judge = lambda _messages: next(answers)
    result = judge_interview(llm, "Support", [], make_questions())
    assert len(llm.calls) == 2
    assert result.question_scores[0]["score"] == 4
    assert result.format_attempts == 2  # valid only after the retry (D77)


def test_invalid_output_twice_raises() -> None:
    llm = FakeLLM()
    llm.judge = lambda _messages: {"questions": [{"position": 1, "score": 9}], "summary": ""}
    with pytest.raises(JudgeError):
        judge_interview(llm, "Support", [], make_questions())
    assert len(llm.calls) == 2


def test_made_up_quote_is_retried_then_fixed() -> None:
    answers = iter([judgement("I gave a full refund and a voucher"), judgement("checked the order")])
    llm = FakeLLM()
    llm.judge = lambda _messages: next(answers)
    result = judge_interview(llm, "Support", [], make_questions())
    assert [call["name"] for call in llm.calls] == ["score", "score_retry_quotes"]
    assert result.question_scores[0]["quotes"] == ["checked the order"]
    assert result.question_scores[0]["verified"] is True
    # The first try's made-up quote is still counted for the evals (D65), though nothing was removed.
    assert result.question_scores[0]["quote_check"] == {"proposed": 1, "invalid_first_try": 1, "removed": 0}


def test_quote_still_wrong_after_retry_is_marked_unverified() -> None:
    llm = FakeLLM()
    llm.judge = lambda _messages: judgement("I gave a full refund and a voucher", score=5)
    result = judge_interview(llm, "Support", [], make_questions())
    assert result.question_scores[0]["verified"] is False
    assert result.question_scores[0]["quotes"] == []  # the made-up quote is not shown as evidence
    assert result.question_scores[0]["quote_check"] == {"proposed": 1, "invalid_first_try": 1, "removed": 1}
    assert result.recommendation == "Review"


def test_valid_quotes_are_counted_as_proposed_and_none_invalid() -> None:
    llm = FakeLLM()
    llm.judge = lambda _messages: judgement("refunded the delivery fee")
    result = judge_interview(llm, "Support", [], make_questions())
    assert result.question_scores[0]["quote_check"] == {"proposed": 1, "invalid_first_try": 0, "removed": 0}


def test_judge_prompt_marks_transcript_as_data_and_ignores_style() -> None:
    llm = FakeLLM()
    llm.judge = lambda _messages: judgement("checked the order")
    judge_interview(llm, "Support", [], make_questions())
    system, user = llm.calls[0]["messages"][0]["content"], llm.calls[0]["messages"][1]["content"]
    assert "accent, grammar" in system
    assert "<transcript>" in user


# ---------- Whole flow through the API ----------
def quoting_judge(messages: list[Message]) -> dict:
    """A fake judge that quotes the first candidate line of each question, like a good LLM would."""
    prompt = messages[1]["content"]
    blocks = re.findall(r"Question (\d+): .*?Conversation:\n(.*?)\n\n", prompt + "\n\n", re.S)
    questions = []
    for position, conversation in blocks:
        line = next(line for line in conversation.splitlines() if line.startswith("Candidate: "))
        questions.append({"position": int(position), "score": 4, "quotes": [line[11:40]], "reason": "Relevant."})
    return {"questions": questions, "summary": "Consistent, relevant answers."}


def finish_interview(client: TestClient, token: str) -> None:
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    for _ in range(5):
        client.post(f"/interview/{token}/message", json={"text": ANSWER})
    client.post(f"/interview/{token}/message", json={"text": "No, that's all, thank you."})


def test_report_is_written_after_the_interview(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    fake_llm.judge = quoting_judge
    candidate_id, token = create_candidate(client, auth_headers)
    finish_interview(client, token)  # the TestClient runs background tasks before returning

    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["status"] == "scored"
    assert report["report_status"] == "ready"
    assert report["recommendation"] == "Advance"
    assert len(report["scores"]) == 5
    assert all(score["verified"] for score in report["scores"])
    assert report["scores"][0]["quotes"][0] in ANSWER
    # The candidate side still shows no score or recommendation.
    candidate_view = client.get(f"/interview/{token}").json()
    assert "Advance" not in str(candidate_view) and "score" not in str(candidate_view)


def test_failed_scoring_can_be_retried(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    fake_llm.judge = lambda _messages: "not json"
    candidate_id, token = create_candidate(client, auth_headers)
    finish_interview(client, token)
    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["report_status"] == "failed"
    assert report["status"] == "completed"

    fake_llm.judge = quoting_judge
    assert client.post(f"/candidates/{candidate_id}/rescore", headers=auth_headers).status_code == 202
    report = client.get(f"/candidates/{candidate_id}/report", headers=auth_headers).json()
    assert report["report_status"] == "ready"
