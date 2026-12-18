"""The interview engine: connects the state machine, the LLM, retrieval and the database.

Used by the text chat API now and by the voice pipeline later, so the interview logic
exists in exactly one place.

One candidate message = at most two LLM calls:
1. classify the message (the LLM calls one tool),
2. write the flexible part of the reply (skipped when a template is enough).
"""

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sahayak import tracing
from sahayak.config import Settings
from sahayak.db import utcnow
from sahayak.interview import prompts
from sahayak.interview.guard import asks_about_evaluation, leaks_internal_info, normalize, to_spoken_text
from sahayak.interview.state_machine import (
    Action,
    InterviewState,
    Phase,
    Step,
    Transition,
    force_close,
    next_step,
    start_state,
)
from sahayak.interview.tools import parse_action, tools_for
from sahayak.llm import LLM, Message
from sahayak.models import Candidate, CandidateStatus, ConsentRecord, InterviewSession, Screening, Turn
from sahayak.retrieval import Embedder, RetrievedChunk, index_screening, search_scored

logger = logging.getLogger(__name__)


class InterviewError(Exception):
    """Base class for problems the API reports to the candidate."""


class ConsentRequiredError(InterviewError):
    pass


class InterviewNotStartedError(InterviewError):
    pass


class InterviewFinishedError(InterviewError):
    pass


class InterviewCancelledError(InterviewError):
    """The recruiter cancelled this interview (checked again here for calls already running)."""


@dataclass
class EngineReply:
    text: str
    phase: Phase
    finished: bool
    agent_turn_id: int | None = None  # the saved agent turn (voice stores its latency there)
    replayed: bool = False  # True if this message was already handled: nothing new happened
    state_before: InterviewState | None = None  # where the interview was before this message (D73)


@dataclass(frozen=True)
class CutOffs:
    """Voice only (D77): how many times the agent ended one answer too early.

    The candidate kept talking after the agent decided they had finished, so the parts were
    joined into one answer (D73). heard: how many of those times the agent's voice had already
    started, so the candidate heard it talk over them.
    """

    total: int = 0
    heard: int = 0


@dataclass
class RoleAnswer:
    """An answer to a question about the job, and what it was based on (D66)."""

    text: str
    sources: dict[str, Any]  # saved on the agent turn, shown to the recruiter, never spoken


@dataclass
class WrittenReply:
    text: str
    sources: dict[str, Any] | None = None  # only for role answers


class InterviewEngine:
    def __init__(self, db: Session, llm: LLM, embedder: Embedder, settings: Settings) -> None:
        self.db = db
        self.llm = llm
        self.embedder = embedder
        self.settings = settings

    # ---------- Public API ----------
    def record_consent(self, candidate: Candidate) -> None:
        if candidate.consent is None:
            candidate.consent = ConsentRecord(notice_version=prompts.CONSENT_NOTICE_VERSION)
            self.db.commit()

    def start(self, candidate: Candidate, channel: str = "text") -> EngineReply:
        """Greet the candidate and ask question 1. If already started, resume where they left off."""
        self._check_not_cancelled(candidate)
        if candidate.consent is None:
            raise ConsentRequiredError("The candidate must accept the notice first")
        if candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED):
            raise InterviewFinishedError("This interview is already finished")

        session = self.current_session(candidate)
        if session is not None:  # page refresh or reconnect: repeat the last thing we said
            # Accepting consent on the text page creates the session as "text"; if the candidate
            # then continues by voice, it is a voice interview (it has a recording). See D54.
            if channel == "voice" and session.channel != "voice":
                session.channel = "voice"
                self.db.commit()
            last_agent_text = next(
                (turn.text for turn in reversed(session.turns) if turn.speaker == "agent"), ""
            )
            return EngineReply(last_agent_text, Phase(session.state), finished=False)

        screening = candidate.screening
        self._prepare_retrieval(screening)
        state = start_state()
        text = prompts.greeting(
            candidate.name,
            screening.role,
            len(screening.questions),
            screening.language_mode,
            screening.questions[0].text,
        )
        session = InterviewSession(
            channel=channel,
            state=state.phase,
            question_index=0,
            follow_up_used=False,
            config_snapshot=screening.snapshot(),
            prompt_version=prompts.PROMPT_VERSION,
            model=self.settings.llm_model,
        )
        session.turns.append(Turn(speaker="agent", text=text, question_position=1, action="greeting"))
        candidate.sessions.append(session)  # saved together with the candidate (cascade)
        candidate.move_to(CandidateStatus.IN_PROGRESS)
        self.db.commit()
        return EngineReply(text, state.phase, finished=False)

    def handle_message(
        self, candidate: Candidate, text: str, client_turn_id: str | None = None, cut_offs: CutOffs | None = None
    ) -> EngineReply:
        """Process one candidate message and return the agent's reply. Saves both turns.

        client_turn_id makes it safe to send a message again: if a message with this ID was
        already handled, the same reply comes back and nothing changes (no LLM call, no new turns).
        cut_offs: voice only, saved on the candidate's turn for the interruption metric (D77).
        """
        self._check_not_cancelled(candidate)
        if client_turn_id:
            earlier = self._earlier_reply(candidate, client_turn_id)
            if earlier is not None:
                return earlier
        session = self.current_session(candidate)
        if session is None:
            if candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED):
                raise InterviewFinishedError("This interview is already finished")
            raise InterviewNotStartedError("The interview has not started yet")
        text = text.strip()
        if not text:
            raise ValueError("Empty message")

        screening = candidate.screening
        state = self._state(session)
        candidate_turn = Turn(
            speaker="candidate",
            text=text,
            question_position=self._position(state),
            client_turn_id=client_turn_id,
            started_at=utcnow(),
            cut_offs=cut_offs.total if cut_offs else None,
            cut_offs_heard=cut_offs.heard if cut_offs else None,
        )
        session.turns.append(candidate_turn)

        try:
            # One trace per candidate message; all traces of this candidate share a session id.
            with tracing.span("interview_turn", f"candidate-{candidate.id}", input=text) as trace:
                transition, arguments = self._decide(session, state, screening, text)
                written = self._write_reply(transition, arguments, state, session, screening, text)
                reply = written.text
                trace.update(output=reply, metadata={"action": transition.action, "step": transition.step})

            candidate_turn.action = transition.action
            new_state = transition.state
            session.state = new_state.phase
            session.question_index = new_state.question_index
            session.follow_up_used = new_state.follow_up_used
            agent_turn = Turn(
                speaker="agent",
                text=reply,
                question_position=self._position(new_state),
                action=transition.step,
                sources=written.sources,
            )
            session.turns.append(agent_turn)
            finished = new_state.phase == Phase.DONE
            if finished:
                session.ended_at = utcnow()
                candidate.move_to(CandidateStatus.COMPLETED)
            self.db.commit()
        except IntegrityError:
            # The same message was being handled twice at once, and the other copy was saved first.
            # The database refused this copy (at the commit, or when SQLAlchemy saved the turn
            # earlier on its own). Keep the other copy's result and give the same reply.
            self.db.rollback()
            earlier = self._earlier_reply(candidate, client_turn_id) if client_turn_id else None
            if earlier is None:
                raise
            return earlier
        except Exception:
            self.db.rollback()  # don't keep a half-processed message
            raise
        return EngineReply(reply, new_state.phase, finished, agent_turn.id, state_before=state)

    def take_back(self, candidate: Candidate, earlier: EngineReply) -> str | None:
        """Undo the last exchange: the candidate's message and the agent's reply to it (D73).

        Voice uses this when the candidate kept talking after the agent had started to reply: what
        the agent heard was only the first part of the answer. The two turns are removed and the
        interview goes back to where it was, so the whole answer can be handled as one message.
        Nothing is committed here: the caller handles the whole answer next, and if that fails the
        rollback restores everything.
        Returns the candidate's earlier words, or None if the exchange can't be taken back
        (something else happened since, or the interview has ended).
        """
        session = self.current_session(candidate)
        if session is None or earlier.finished or earlier.state_before is None or earlier.agent_turn_id is None:
            return None
        turns = session.turns
        if len(turns) < 2 or turns[-1].id != earlier.agent_turn_id or turns[-2].speaker != "candidate":
            return None
        earlier_text = turns[-2].text
        for turn in turns[-2:]:
            session.turns.remove(turn)  # delete-orphan: removing a turn deletes it
        session.state = earlier.state_before.phase
        session.question_index = earlier.state_before.question_index
        session.follow_up_used = earlier.state_before.follow_up_used
        self.db.flush()
        return earlier_text

    def _earlier_reply(self, candidate: Candidate, client_turn_id: str) -> EngineReply | None:
        """The reply already given to the message with this ID, or None if it's a new message."""
        turn = self.db.scalar(
            select(Turn)
            .join(InterviewSession)
            .where(InterviewSession.candidate_id == candidate.id, Turn.client_turn_id == client_turn_id)
        )
        if turn is None:
            return None
        session = turn.session
        reply = next((t for t in session.turns if t.id > turn.id and t.speaker == "agent"), None)
        # "finished" only if that reply was the closing message of the interview.
        finished = session.state == Phase.DONE and reply is not None and reply is session.turns[-1]
        return EngineReply(
            reply.text if reply else "", Phase(session.state), finished, reply.id if reply else None, replayed=True
        )

    @staticmethod
    def _check_not_cancelled(candidate: Candidate) -> None:
        if candidate.status == CandidateStatus.CANCELLED:
            raise InterviewCancelledError(prompts.INTERVIEW_CANCELLED)

    def current_session(self, candidate: Candidate) -> InterviewSession | None:
        """The candidate's unfinished session, if any."""
        for session in reversed(candidate.sessions):
            if session.state != Phase.DONE:
                return session
        return None

    # ---------- Deciding what to do ----------
    def _decide(
        self, session: InterviewSession, state: InterviewState, screening: Screening, text: str
    ) -> tuple[Transition, dict[str, Any]]:
        candidate_turns = sum(1 for turn in session.turns if turn.speaker == "candidate")
        turn_limit = self.settings.max_candidate_turns_per_question * len(screening.questions) + 4
        if candidate_turns > turn_limit:
            return force_close(state), {}  # safety stop: never loop forever

        action, arguments = self._classify(session, state, screening, text)
        return next_step(state, action, len(screening.questions)), arguments

    def _classify(
        self, session: InterviewSession, state: InterviewState, screening: Screening, text: str
    ) -> tuple[Action | None, dict[str, Any]]:
        if state.phase == Phase.QUESTION:
            situation = (
                f'Current interview question: "{screening.questions[state.question_index].text}"\n'
                f"Follow-up already asked for this question: {'yes' if state.follow_up_used else 'no'}"
            )
        else:
            situation = "All questions are done. The agent asked if the candidate has questions about the role."
        messages: list[Message] = [
            {"role": "system", "content": prompts.CLASSIFIER_SYSTEM},
            {
                "role": "user",
                "content": (
                    f"{situation}\n"
                    f'Agent\'s last message: "{self._last_agent_text(session)}"\n'
                    f"{prompts.classifier_language_note(screening.language_mode)}\n\n"
                    f"Candidate's latest message:\n{prompts.wrap_candidate_message(text)}"
                ),
            },
        ]
        result = self.llm.complete(
            messages, name="classify", tools=tools_for(state.phase), temperature=0, interactive=True
        )
        if result.tool_call is None:
            return None, {}
        return parse_action(result.tool_call.name), result.tool_call.arguments

    # ---------- Writing the reply ----------
    def _write_reply(
        self,
        transition: Transition,
        arguments: dict[str, Any],
        old_state: InterviewState,
        session: InterviewSession,
        screening: Screening,
        text: str,
    ) -> WrittenReply:
        step = transition.step
        questions = screening.questions
        # If the candidate asked how they did (often at the end of a real answer), say clearly that we
        # can't share results. Fixed text, no LLM call, so nothing can leak.
        asked_for_result = asks_about_evaluation(text)
        if step in (Step.ACKNOWLEDGE_AND_ASK_NEXT, Step.ACKNOWLEDGE_AND_INVITE_QUESTIONS):
            if transition.action == Action.OFF_TOPIC:
                # The redirect limit was reached (D75): move on with a fixed sentence, don't thank them.
                acknowledgement = f"{prompts.SAFE_REFUSAL} {prompts.MOVE_ON}" if asked_for_result else prompts.MOVE_ON
            elif asked_for_result:
                acknowledgement = f"{prompts.DEFAULT_ACKNOWLEDGEMENT} {prompts.SAFE_REFUSAL}"
            else:
                acknowledgement = self._acknowledgement(arguments, screening)
            if step == Step.ACKNOWLEDGE_AND_ASK_NEXT:
                return WrittenReply(f"{acknowledgement} {questions[transition.state.question_index].text}")
            return WrittenReply(f"{acknowledgement} {prompts.INVITE_QUESTIONS}")
        if step == Step.ASK_FOLLOW_UP:
            # Two sentences: it may first name what the candidate already gave, then ask for the rest (D75).
            follow_up = to_spoken_text(str(arguments.get("follow_up_question", "")), max_sentences=2)
            if not follow_up or leaks_internal_info(follow_up, self._rubric_texts(screening)):
                follow_up = prompts.DEFAULT_FOLLOW_UP
            return WrittenReply(f"{prompts.SAFE_REFUSAL} {follow_up}" if asked_for_result else follow_up)
        if step == Step.ANSWER_ROLE_QUESTION:
            answer = self.answer_role_question(screening, str(arguments.get("question") or text), text)
            suffix = prompts.CONTINUE_ANSWER if old_state.phase == Phase.QUESTION else prompts.ANY_OTHER_QUESTIONS
            return WrittenReply(f"{answer.text} {suffix}", answer.sources)
        if step == Step.REPEAT:
            return WrittenReply(self._repeat(arguments, session, old_state, screening, text))
        if step == Step.REDIRECT:
            if asked_for_result:
                redirect = prompts.SAFE_REFUSAL
            else:
                redirect = self._generate(screening, prompts.REDIRECT_TASK, text, prompts.DEFAULT_REDIRECT, 1)
            return WrittenReply(f"{redirect} {self._pending_question(session, old_state, screening)}")
        return WrittenReply(prompts.closing(session.candidate.name))  # Step.CLOSE

    def _repeat(
        self,
        arguments: dict[str, Any],
        session: InterviewSession,
        state: InterviewState,
        screening: Screening,
        candidate_text: str,
    ) -> str:
        """Say the question again: word for word, or in simpler words if the candidate didn't understand it.

        The classifier must say why (D69): "didnt_hear" gets the exact question (fixed text);
        "didnt_understand" gets the simpler version it wrote inside the same call, so there is no
        second LLM call. That version is checked like a follow-up; if it is missing or unsafe, or we
        are past the questions, the exact question is repeated.
        """
        question = self._pending_question(session, state, screening)
        simpler = to_spoken_text(str(arguments.get("simpler_question") or ""), max_sentences=2)
        understood = arguments.get("reason") != "didnt_understand"
        # The model sometimes copies the candidate's own words back ("What do you mean by X?").
        echoes_candidate = bool(simpler) and normalize(simpler) in normalize(candidate_text)
        if (
            understood
            or state.phase != Phase.QUESTION
            or not simpler
            or echoes_candidate
            or leaks_internal_info(simpler, self._rubric_texts(screening))
        ):
            return prompts.repeat(question)
        if "?" not in simpler:  # it explained a word but forgot to ask: ask the exact question too
            simpler = f"{simpler} {question}"
        return prompts.repeat_simpler(simpler)

    def _acknowledgement(self, arguments: dict[str, Any], screening: Screening) -> str:
        """The sentence the classifier wrote inside answer_complete (D55): no second LLM call.

        Other ways of moving on (a second follow-up turned into "move on", the safety stop) carry
        no sentence, so they use the fixed one.
        """
        acknowledgement = to_spoken_text(str(arguments.get("acknowledgement") or ""), max_sentences=1)
        if not acknowledgement:
            return prompts.DEFAULT_ACKNOWLEDGEMENT
        if leaks_internal_info(acknowledgement, self._rubric_texts(screening)):
            logger.warning("Blocked an acknowledgement that mentioned evaluation details")
            return prompts.SAFE_REFUSAL
        return acknowledgement

    def answer_role_question(self, screening: Screening, question: str, original_text: str) -> RoleAnswer:
        """Answer a question about the job from the JD and FAQ only (public: evals.rag_eval uses it too)."""
        chunks = self._search(screening, question)
        minimum = self.settings.retrieval_min_similarity
        used = bool(chunks) and chunks[0].similarity >= minimum
        sources = {
            "used": used,
            "min_similarity": minimum,
            "chunks": [
                {"source": chunk.source, "text": chunk.text, "similarity": round(chunk.similarity, 3)} for chunk in chunks
            ],
        }
        if not used:
            # Nothing in the JD/FAQ is close to this question, so there is nothing to answer from.
            # Fixed text, no LLM call: the LLM can't guess, and it saves a call (D66).
            return RoleAnswer(prompts.RECRUITER_WILL_FOLLOW_UP, sources)
        job_info = "\n".join(f"- {chunk.text}" for chunk in chunks)
        task = f"{prompts.ROLE_ANSWER_TASK}\n\nJob information:\n{job_info}"
        return RoleAnswer(self._generate(screening, task, original_text, prompts.RECRUITER_WILL_FOLLOW_UP, 2), sources)

    def _generate(self, screening: Screening, task: str, candidate_text: str, fallback: str, max_sentences: int) -> str:
        """Ask the LLM for a short spoken reply, then clean it and check it for leaks."""
        messages: list[Message] = [
            {"role": "system", "content": prompts.persona_system(screening.role, screening.language_mode)},
            {"role": "user", "content": f"{task}\n\n{prompts.wrap_candidate_message(candidate_text)}"},
        ]
        try:
            reply = to_spoken_text(self.llm.complete(messages, name="reply", interactive=True).text, max_sentences)
        except Exception:  # this sentence is optional: a fixed one keeps the interview going
            logger.exception("Could not write the reply sentence; using the fixed fallback")
            return fallback
        if not reply:
            return fallback
        if leaks_internal_info(reply, self._rubric_texts(screening)):
            logger.warning("Blocked a reply that mentioned evaluation details")
            return prompts.SAFE_REFUSAL
        return reply

    # ---------- Small helpers ----------
    def _prepare_retrieval(self, screening: Screening) -> None:
        """Embed the job description and FAQ once, before the first role question."""
        try:
            index_screening(self.db, screening, self.embedder, self.settings.retrieval_chunk_chars)
        except Exception:  # the interview still works; role questions get "a recruiter will follow up"
            self.db.rollback()
            logger.exception("Could not index the job description for retrieval")

    def _search(self, screening: Screening, question: str) -> list[RetrievedChunk]:
        try:  # chunks were built in start(), so this never commits half a message
            return search_scored(self.db, screening.id, question, self.embedder, self.settings.retrieval_top_k)
        except Exception:
            logger.exception("Retrieval failed")
            return []

    @staticmethod
    def _state(session: InterviewSession) -> InterviewState:
        """The interview state saved on the session.

        The redirect count isn't a column: it is counted from the agent's saved redirects on the
        current question (D75), so it needs no migration and is right after take_back too.
        """
        phase = Phase(session.state)
        position = session.question_index + 1 if phase == Phase.QUESTION else None
        redirects = sum(
            1
            for turn in session.turns
            if turn.speaker == "agent" and turn.action == Step.REDIRECT and turn.question_position == position
        )
        return InterviewState(phase, session.question_index, session.follow_up_used, redirects)

    @staticmethod
    def _position(state: InterviewState) -> int | None:
        """1-based question number a turn belongs to (None after the last question)."""
        return state.question_index + 1 if state.phase == Phase.QUESTION else None

    @staticmethod
    def _rubric_texts(screening: Screening) -> list[str]:
        return [text for q in screening.questions for text in (q.rubric_1, q.rubric_3, q.rubric_5)]

    @staticmethod
    def _last_agent_text(session: InterviewSession) -> str:
        return next((turn.text for turn in reversed(session.turns) if turn.speaker == "agent"), "")

    @staticmethod
    def _pending_question(session: InterviewSession, state: InterviewState, screening: Screening) -> str:
        """The question the candidate should be answering right now."""
        if state.phase != Phase.QUESTION:
            return prompts.ANY_OTHER_QUESTIONS
        position = state.question_index + 1
        if state.follow_up_used:  # repeat the follow-up, not the main question
            for turn in reversed(session.turns):
                if turn.speaker == "agent" and turn.question_position == position and turn.action == Step.ASK_FOLLOW_UP:
                    return turn.text
        return screening.questions[state.question_index].text
