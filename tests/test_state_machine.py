"""The interview order is decided by code: these tests pin it down."""

import pytest

from sahayak.interview.state_machine import (
    MAX_REDIRECTS,
    Action,
    InterviewState,
    Phase,
    Step,
    force_close,
    next_step,
    start_state,
)


def test_full_order_questions_then_candidate_questions_then_done() -> None:
    state = start_state()
    assert state == InterviewState(Phase.QUESTION, question_index=0)
    for expected_index in range(1, 5):
        transition = next_step(state, Action.ANSWER_COMPLETE, question_count=5)
        state = transition.state
        assert transition.step == Step.ACKNOWLEDGE_AND_ASK_NEXT
        assert state.question_index == expected_index
    transition = next_step(state, Action.ANSWER_COMPLETE, question_count=5)
    assert transition.step == Step.ACKNOWLEDGE_AND_INVITE_QUESTIONS
    assert transition.state.phase == Phase.CANDIDATE_QUESTIONS
    transition = next_step(transition.state, Action.NO_MORE_QUESTIONS, question_count=5)
    assert transition.step == Step.CLOSE
    assert transition.state.phase == Phase.DONE


def test_only_one_follow_up_per_question() -> None:
    first = next_step(start_state(), Action.ANSWER_VAGUE, question_count=5)
    assert first.step == Step.ASK_FOLLOW_UP
    assert first.state.follow_up_used

    second = next_step(first.state, Action.ANSWER_VAGUE, question_count=5)
    assert second.step == Step.ACKNOWLEDGE_AND_ASK_NEXT  # a second follow-up becomes "move on"
    assert second.action == Action.ANSWER_COMPLETE
    assert second.state == InterviewState(Phase.QUESTION, question_index=1, follow_up_used=False)


def test_follow_up_allowed_again_on_the_next_question() -> None:
    state = next_step(start_state(), Action.ANSWER_VAGUE, 5).state
    state = next_step(state, Action.ANSWER_COMPLETE, 5).state
    assert next_step(state, Action.ANSWER_VAGUE, 5).step == Step.ASK_FOLLOW_UP


@pytest.mark.parametrize(
    ("action", "step"),
    [
        (Action.ROLE_QUESTION, Step.ANSWER_ROLE_QUESTION),
        (Action.REPEAT_REQUEST, Step.REPEAT),
        (Action.OFF_TOPIC, Step.REDIRECT),
    ],
)
def test_side_actions_keep_the_current_question(action: Action, step: Step) -> None:
    state = InterviewState(Phase.QUESTION, question_index=2, follow_up_used=True)
    transition = next_step(state, action, question_count=5)
    assert transition.step == step
    assert (transition.state.phase, transition.state.question_index) == (Phase.QUESTION, 2)
    assert transition.state.follow_up_used


def test_off_topic_moves_on_after_the_redirect_limit() -> None:
    """D75: a candidate who keeps going off topic is not asked the same question forever."""
    state = InterviewState(Phase.QUESTION, question_index=1, follow_up_used=True)
    for count in range(1, MAX_REDIRECTS + 1):
        transition = next_step(state, Action.OFF_TOPIC, question_count=5)
        assert transition.step == Step.REDIRECT
        state = transition.state
        assert state.redirects == count
    transition = next_step(state, Action.OFF_TOPIC, question_count=5)
    assert transition.step == Step.ACKNOWLEDGE_AND_ASK_NEXT
    assert transition.action == Action.OFF_TOPIC  # the reply says "let's move on", not "thank you"
    assert transition.state == InterviewState(Phase.QUESTION, question_index=2)  # the count starts again


def test_repeat_requests_do_not_count_as_redirects() -> None:
    state = InterviewState(Phase.QUESTION, redirects=MAX_REDIRECTS)
    assert next_step(state, Action.REPEAT_REQUEST, question_count=5).step == Step.REPEAT


def test_redirect_limit_on_the_last_question_and_after_it() -> None:
    last = InterviewState(Phase.QUESTION, question_index=4, redirects=MAX_REDIRECTS)
    assert next_step(last, Action.OFF_TOPIC, 5).step == Step.ACKNOWLEDGE_AND_INVITE_QUESTIONS
    candidate_questions = InterviewState(Phase.CANDIDATE_QUESTIONS, question_index=4, redirects=MAX_REDIRECTS)
    transition = next_step(candidate_questions, Action.OFF_TOPIC, 5)
    assert transition.step == Step.CLOSE
    assert transition.state.phase == Phase.DONE


def test_action_not_allowed_in_phase_uses_a_safe_fallback() -> None:
    # "no more questions" makes no sense while answering a question: move on instead.
    transition = next_step(start_state(), Action.NO_MORE_QUESTIONS, question_count=5)
    assert transition.action == Action.ANSWER_COMPLETE
    # "answer complete" during the candidate's questions: try to answer their question.
    state = InterviewState(Phase.CANDIDATE_QUESTIONS, question_index=4)
    assert next_step(state, Action.ANSWER_COMPLETE, 5).step == Step.ANSWER_ROLE_QUESTION
    # No tool at all.
    assert next_step(start_state(), None, 5).action == Action.ANSWER_COMPLETE


def test_no_messages_accepted_after_done() -> None:
    with pytest.raises(ValueError):
        next_step(InterviewState(Phase.DONE), Action.ANSWER_COMPLETE, question_count=5)


def test_force_close_ends_the_interview() -> None:
    transition = force_close(InterviewState(Phase.QUESTION, question_index=1))
    assert transition.step == Step.CLOSE
    assert transition.state.phase == Phase.DONE
