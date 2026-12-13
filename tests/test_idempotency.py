"""A message sent twice (a retry, a double click) is handled once: idempotency with client turn IDs."""

from fastapi.testclient import TestClient

from sahayak.config import Settings
from sahayak.db import session_factory
from sahayak.fakes import FakeEmbedder, FakeLLM
from sahayak.interview.engine import InterviewEngine
from sahayak.models import Candidate, Turn
from tests.conftest import create_candidate

ANSWER = "I handled about forty customer calls a day at my last job and solved most issues."


def send(client: TestClient, token: str, text: str, turn_id: str | None = None) -> dict:
    body = {"text": text} if turn_id is None else {"text": text, "client_turn_id": turn_id}
    response = client.post(f"/interview/{token}/message", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def candidate_turns() -> int:
    with session_factory()() as db:
        return db.query(Turn).filter(Turn.speaker == "candidate").count()


def classify_calls(llm: FakeLLM) -> int:
    return sum(1 for call in llm.calls if call["name"] == "classify")


def test_the_same_message_twice_is_handled_once(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})

    first = send(client, token, ANSWER, "turn-0001")
    calls = classify_calls(fake_llm)
    again = send(client, token, ANSWER, "turn-0001")  # e.g. the browser retried after a timeout

    assert again == first  # the same reply
    assert classify_calls(fake_llm) == calls  # no new LLM call
    assert candidate_turns() == 1  # saved once
    # The interview moved forward once: the next message answers question 2, not 3.
    assert "Question number 3" in send(client, token, ANSWER, "turn-0002")["reply"]


def test_different_ids_with_the_same_text_are_both_counted(client: TestClient, auth_headers: dict[str, str]) -> None:
    """A candidate may really say the same thing twice ("yes"); only the ID decides."""
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    send(client, token, ANSWER, "turn-0001")
    send(client, token, ANSWER, "turn-0002")
    send(client, token, ANSWER)  # no ID: works as before
    assert candidate_turns() == 3


def test_an_old_message_sent_again_changes_nothing(client: TestClient, auth_headers: dict[str, str]) -> None:
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    first = send(client, token, ANSWER, "turn-0001")
    send(client, token, ANSWER, "turn-0002")
    late_copy = send(client, token, ANSWER, "turn-0001")  # arrives late, out of order
    assert late_copy == first
    assert candidate_turns() == 2
    assert "Question number 4" in send(client, token, ANSWER, "turn-0003")["reply"]


def test_resending_the_last_message_does_not_score_twice(
    client: TestClient, auth_headers: dict[str, str], fake_llm: FakeLLM
) -> None:
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    for number in range(1, 6):
        send(client, token, ANSWER, f"turn-000{number}")
    last = send(client, token, "No, that's all. Thank you!", "turn-last")
    assert last["finished"] is True
    scoring_calls = sum(1 for call in fake_llm.calls if call["name"].startswith("score"))
    assert scoring_calls >= 1  # scored once, in the background

    again = send(client, token, "No, that's all. Thank you!", "turn-last")
    assert again == last  # the closing message again, not "interview already finished"
    assert sum(1 for call in fake_llm.calls if call["name"].startswith("score")) == scoring_calls


def test_the_same_id_in_another_interview_is_a_new_message(client: TestClient, auth_headers: dict[str, str]) -> None:
    _, first_token = create_candidate(client, auth_headers)
    _, second_token = create_candidate(client, auth_headers)
    for token in (first_token, second_token):
        client.post(f"/interview/{token}/start", json={"accept_consent": True})
        send(client, token, ANSWER, "turn-0001")
    assert candidate_turns() == 2


def test_two_copies_at_the_same_moment_move_the_interview_once(
    client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    """Both copies pass the "already handled?" check before either is saved. The database's
    unique constraint stops the second save, and the engine returns the first one's reply."""
    candidate_id, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    first = send(client, token, ANSWER, "turn-0001")  # the copy that saved first

    with session_factory()() as db:
        engine = InterviewEngine(db, FakeLLM(), FakeEmbedder(), settings)
        real_check = engine._earlier_reply
        checks: list[str] = []

        def check(candidate: Candidate, turn_id: str):  # type: ignore[no-untyped-def]
            checks.append(turn_id)
            # The first check runs before the other copy is saved, so it finds nothing.
            return None if len(checks) == 1 else real_check(candidate, turn_id)

        engine._earlier_reply = check  # type: ignore[method-assign]
        result = engine.handle_message(db.get(Candidate, candidate_id), ANSWER, "turn-0001")

    assert len(checks) == 2  # checked again after the database refused the duplicate

    assert result.replayed is True
    assert result.text == first["reply"]
    assert candidate_turns() == 1


def test_badly_formed_ids_are_refused(client: TestClient, auth_headers: dict[str, str]) -> None:
    _, token = create_candidate(client, auth_headers)
    client.post(f"/interview/{token}/start", json={"accept_consent": True})
    for bad in ("short", "has spaces in it", "x" * 65, "semi;colon-1234"):
        response = client.post(f"/interview/{token}/message", json={"text": ANSWER, "client_turn_id": bad})
        assert response.status_code == 422, bad
