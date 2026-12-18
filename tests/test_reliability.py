"""The reliability metrics (D77): question repetition, interruptions, judge output validity."""

from fastapi.testclient import TestClient

from sahayak.fakes import FakeLLM
from sahayak.interview import prompts
from sahayak.reliability import Interruptions, OutputValidity, Repetition, interruptions, output_validity, repetition
from tests.conftest import create_candidate
from tests.test_scoring import finish_interview, quoting_judge

QUESTION_1 = "Tell me about a time you dealt with an upset customer. What did you do?"
QUESTION_2 = "Why do you want this job?"
FOLLOW_UP = "Can you describe the specific steps you took to resolve the customer's issue?"


def turn(speaker: str, text: str, action: str | None) -> dict:
    return {"speaker": speaker, "text": text, "question_position": 1, "action": action}


def test_the_third_voice_call_loop_is_counted() -> None:
    """The real call of D75: the follow-up was asked three times, twice without being asked for."""
    turns = [
        turn("agent", f"Hi Rahul, let's begin. {QUESTION_1}", "greeting"),
        turn("candidate", "I listen first, then solve it.", "answer_vague"),
        turn("agent", FOLLOW_UP, "ask_follow_up"),
        turn("candidate", "Why? I answered the question.", "off_topic"),
        turn("agent", f"I understand, let's continue with the interview. {FOLLOW_UP}", "redirect"),
        turn("candidate", "I literally told you the steps.", "off_topic"),
        turn("agent", f"I understand, let's continue with the interview. {FOLLOW_UP}", "redirect"),
    ]
    assert repetition(turns, [QUESTION_1, QUESTION_2]) == Repetition(asked=4, repeated=2, most_times=3)


def test_repeats_the_candidate_asked_for_are_not_counted() -> None:
    turns = [
        turn("agent", f"Let's begin. {QUESTION_1}", "greeting"),
        turn("candidate", "Sorry, can you repeat that?", "repeat_request"),
        turn("agent", prompts.repeat(QUESTION_1), "repeat"),
        turn("candidate", "I calmed the customer down and refunded the fee.", "answer_complete"),
        turn("agent", f"Thank you for sharing that. {QUESTION_2}", "acknowledge_and_ask_next"),
    ]
    assert repetition(turns, [QUESTION_1, QUESTION_2]) == Repetition(asked=3, repeated=0, most_times=2)


def test_a_follow_up_after_the_fixed_refusal_is_still_recognised() -> None:
    """A follow-up can start with the fixed "I can't share evaluation details" sentence."""
    turns = [
        turn("agent", QUESTION_1, "greeting"),
        turn("agent", f"{prompts.SAFE_REFUSAL} {FOLLOW_UP}", "ask_follow_up"),
        turn("agent", f"Let's stay focused. {FOLLOW_UP}", "redirect"),
    ]
    assert repetition(turns, [QUESTION_1]) == Repetition(asked=3, repeated=1, most_times=2)


def test_interruptions_count_measured_voice_answers_only() -> None:
    # None: a text answer (or older); 0: measured, no cut-off; 1 and 2: ended too early.
    result = interruptions([(None, None), (0, 0), (1, 0), (2, 1)])
    assert result == Interruptions(answers=3, cut_off=2, heard=1)


def test_output_validity_skips_failures_that_are_not_about_the_json() -> None:
    result = output_validity(
        [
            ("ready", 1, None),
            ("ready", 2, None),
            ("failed", None, "JudgeError: Expected exactly one entry for each question"),
            ("failed", None, "RateLimitError: too many requests"),  # says nothing about the JSON
            ("ready", None, None),  # a report from before D77
        ]
    )
    assert result == OutputValidity(first_try=1, after_retry=1, failed=1)
    assert result.total == 3


def test_reliability_report_on_real_interviews(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    from scripts.reliability_report import reliability_table

    fake_llm.judge = quoting_judge
    _, token = create_candidate(client, auth_headers)
    finish_interview(client, token)  # five full text answers, then the report is written
    table = reliability_table()
    assert "| Interviews | 1 (0 voice, 1 text) |" in table
    assert "| Questions asked again without the candidate asking | 0/5 (0%) |" in table
    assert "| Voice answers measured for interruptions (since D77) | 0 |" in table
    assert "| Judge reports: valid JSON on the first try (since D77) | 1/1 (100%) |" in table
