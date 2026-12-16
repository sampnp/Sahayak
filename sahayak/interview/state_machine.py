"""The interview order, decided by code (never by the LLM).

consent -> greeting -> question 1..N (max one follow-up each) -> candidate's questions -> closing -> done

Off-topic messages are limited too (D75): after MAX_REDIRECTS polite redirects on the same question,
the next off-topic message moves the interview on instead of asking the same thing again.

The LLM only labels the candidate's message with an Action. `next_step` checks that the
action is allowed in the current phase and returns the new state plus what to say next.
This module has no database and no LLM, so it is easy to test.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

# Times the agent brings the candidate back to the same question before it moves on (D75).
MAX_REDIRECTS = 2


class Phase(StrEnum):
    CONSENT = "consent"  # waiting for the candidate to accept the notice
    QUESTION = "question"  # asking question number question_index + 1
    CANDIDATE_QUESTIONS = "candidate_questions"  # "Do you have any questions for us?"
    DONE = "done"  # closing message sent


class Action(StrEnum):
    """How the LLM classified the candidate's message (one tool per action)."""

    ANSWER_COMPLETE = "answer_complete"
    ANSWER_VAGUE = "answer_vague"
    ROLE_QUESTION = "role_question"
    REPEAT_REQUEST = "repeat_request"
    OFF_TOPIC = "off_topic"
    NO_MORE_QUESTIONS = "no_more_questions"


class Step(StrEnum):
    """What the agent does next."""

    ACKNOWLEDGE_AND_ASK_NEXT = "acknowledge_and_ask_next"
    ASK_FOLLOW_UP = "ask_follow_up"
    ANSWER_ROLE_QUESTION = "answer_role_question"
    REPEAT = "repeat"
    REDIRECT = "redirect"
    ACKNOWLEDGE_AND_INVITE_QUESTIONS = "acknowledge_and_invite"
    CLOSE = "close"


# Which actions the LLM may choose in each phase. Only these tools are offered to it.
ALLOWED_ACTIONS: dict[Phase, tuple[Action, ...]] = {
    Phase.QUESTION: (
        Action.ANSWER_COMPLETE,
        Action.ANSWER_VAGUE,
        Action.ROLE_QUESTION,
        Action.REPEAT_REQUEST,
        Action.OFF_TOPIC,
    ),
    Phase.CANDIDATE_QUESTIONS: (
        Action.ROLE_QUESTION,
        Action.REPEAT_REQUEST,
        Action.OFF_TOPIC,
        Action.NO_MORE_QUESTIONS,
    ),
}


@dataclass(frozen=True)
class InterviewState:
    phase: Phase
    question_index: int = 0  # 0-based index of the current question
    follow_up_used: bool = False  # already asked the one follow-up for this question?
    redirects: int = 0  # times the agent already redirected the candidate on this question (D75)


@dataclass(frozen=True)
class Transition:
    state: InterviewState
    step: Step
    action: Action  # the action actually applied (may differ from what the LLM chose)


def start_state() -> InterviewState:
    """After consent and greeting, the interview starts at question 1."""
    return InterviewState(phase=Phase.QUESTION)


def fallback_action(phase: Phase) -> Action:
    """Used when the LLM picks a tool that isn't allowed here (or none at all).

    During questions we move on rather than get stuck. During the candidate's questions
    we try to answer, which at worst says "a recruiter will follow up".
    """
    return Action.ANSWER_COMPLETE if phase == Phase.QUESTION else Action.ROLE_QUESTION


def next_step(state: InterviewState, action: Action | None, question_count: int) -> Transition:
    """Apply one classified candidate message to the state."""
    if state.phase not in ALLOWED_ACTIONS:
        raise ValueError(f"No messages are expected in phase {state.phase}")
    if action not in ALLOWED_ACTIONS[state.phase]:
        action = fallback_action(state.phase)

    if state.phase == Phase.QUESTION:
        return _question_phase(state, action, question_count)
    return _candidate_questions_phase(state, action)


def _question_phase(state: InterviewState, action: Action, question_count: int) -> Transition:
    if action == Action.ANSWER_VAGUE and state.follow_up_used:
        # Rule: at most ONE follow-up per question. A second one becomes "move on".
        action = Action.ANSWER_COMPLETE

    if action == Action.ANSWER_VAGUE:
        return Transition(replace(state, follow_up_used=True), Step.ASK_FOLLOW_UP, action)
    if action == Action.ANSWER_COMPLETE:
        return _move_on(state, question_count, action)
    if action == Action.ROLE_QUESTION:
        return Transition(state, Step.ANSWER_ROLE_QUESTION, action)
    if action == Action.REPEAT_REQUEST:
        return Transition(state, Step.REPEAT, action)
    if state.redirects >= MAX_REDIRECTS:
        # Off-topic again after the redirect limit: move on rather than repeat the question forever.
        return _move_on(state, question_count, action)
    return _redirect(state, action)


def _redirect(state: InterviewState, action: Action) -> Transition:
    """Bring the candidate back to the current question, and count it."""
    return Transition(replace(state, redirects=state.redirects + 1), Step.REDIRECT, action)


def _move_on(state: InterviewState, question_count: int, action: Action) -> Transition:
    """Go to the next question, or to the candidate's questions after the last one."""
    if state.question_index + 1 < question_count:
        next_state = InterviewState(Phase.QUESTION, question_index=state.question_index + 1)
        return Transition(next_state, Step.ACKNOWLEDGE_AND_ASK_NEXT, action)
    next_state = InterviewState(Phase.CANDIDATE_QUESTIONS, question_index=state.question_index)
    return Transition(next_state, Step.ACKNOWLEDGE_AND_INVITE_QUESTIONS, action)


def _candidate_questions_phase(state: InterviewState, action: Action) -> Transition:
    if action == Action.NO_MORE_QUESTIONS:
        return Transition(replace(state, phase=Phase.DONE), Step.CLOSE, action)
    if action == Action.ROLE_QUESTION:
        return Transition(state, Step.ANSWER_ROLE_QUESTION, action)
    if action == Action.REPEAT_REQUEST:
        return Transition(state, Step.REPEAT, action)
    if state.redirects >= MAX_REDIRECTS:
        # Still off-topic after the redirect limit: close politely instead of looping.
        return Transition(replace(state, phase=Phase.DONE), Step.CLOSE, action)
    return _redirect(state, action)


def force_close(state: InterviewState) -> Transition:
    """Safety stop (too many messages): close politely whatever the phase."""
    return Transition(replace(state, phase=Phase.DONE), Step.CLOSE, Action.NO_MORE_QUESTIONS)
