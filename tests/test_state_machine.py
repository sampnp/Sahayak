"""The interview order is decided by code: these tests pin it down."""

import pytest

from sahayak.interview.state_machine import (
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
    assert transition.state == state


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
