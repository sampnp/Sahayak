"""Candidate-facing interview endpoints. No login: the secret link token identifies the candidate.

These responses never include scores, the rubric or internal labels, only the conversation.
"""

import logging
from typing import Annotated

import openai
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select

from sahayak.api.deps import DbDep, SettingsDep, embedder_dependency, llm_dependency
from sahayak.db import utcnow
from sahayak.interview import prompts
from sahayak.interview.engine import (
    ConsentRequiredError,
    EngineReply,
    InterviewEngine,
    InterviewCancelledError,
    InterviewFinishedError,
    InterviewNotStartedError,
)
from sahayak.llm import LLM
from sahayak.models import Candidate, CandidateStatus, InterviewSession, Turn
from sahayak.retrieval import Embedder
from sahayak.scoring.service import score_candidate_in_background
from sahayak.security import hash_link_token
from sahayak.schemas import AgentReply, ChatTurn, InterviewInfo, MessageRequest, StartRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/interview", tags=["candidate interview"])


def get_candidate_by_token(token: str, db: DbDep) -> Candidate:
    candidate = db.scalar(select(Candidate).where(Candidate.link_token_hash == hash_link_token(token)))
    if candidate is None:
        raise HTTPException(status_code=404, detail="This interview link is not valid")
    if candidate.status == CandidateStatus.CANCELLED:
        raise HTTPException(status_code=410, detail=prompts.INTERVIEW_CANCELLED)
    # An expired link can't start an interview, but an interview already running may finish.
    if candidate.link_expires_at < utcnow() and candidate.status == CandidateStatus.INVITED:
        raise HTTPException(status_code=410, detail="This interview link has expired")
    return candidate


CandidateDep = Annotated[Candidate, Depends(get_candidate_by_token)]


def get_engine(
    db: DbDep,
    settings: SettingsDep,
    llm: Annotated[LLM, Depends(llm_dependency)],
    embedder: Annotated[Embedder, Depends(embedder_dependency)],
) -> InterviewEngine:
    return InterviewEngine(db, llm, embedder, settings)


EngineDep = Annotated[InterviewEngine, Depends(get_engine)]


def _run(action: str, call) -> EngineReply:  # type: ignore[no-untyped-def]
    """Run an engine call and turn its errors into clear HTTP errors."""
    try:
        return call()
    except ConsentRequiredError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except InterviewCancelledError as error:
        raise HTTPException(status_code=410, detail=str(error)) from error
    except InterviewFinishedError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InterviewNotStartedError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except openai.APIError as error:  # rate limit after all retries, network problems, ...
        logger.warning("LLM error during %s: %s", action, type(error).__name__)
        raise HTTPException(status_code=503, detail="The interviewer is busy. Please try again in a moment.") from error


@router.get("/{token}", response_model=InterviewInfo)
def interview_info(candidate: CandidateDep, db: DbDep) -> InterviewInfo:
    finished = candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED)
    # Once the interview is over, the link shows only "finished", not the conversation, so someone
    # who gets hold of an old link later can't read the candidate's answers.
    turns = [] if finished else db.scalars(
        select(Turn).join(InterviewSession).where(InterviewSession.candidate_id == candidate.id).order_by(Turn.id)
    )
    return InterviewInfo(
        candidate_name=candidate.name,
        role=candidate.screening.role,
        language_mode=candidate.screening.language_mode,
        # Candidates only see "completed", never whether scoring has happened.
        status=CandidateStatus.COMPLETED if candidate.status == CandidateStatus.SCORED else candidate.status,
        consent_notice=prompts.CONSENT_NOTICE,
        consent_given=candidate.consent is not None,
        transcript=[ChatTurn.model_validate(turn) for turn in turns],
    )


@router.post("/{token}/start", response_model=AgentReply)
def start_interview(body: StartRequest, candidate: CandidateDep, engine: EngineDep) -> AgentReply:
    if not body.accept_consent:
        raise HTTPException(status_code=403, detail="You need to accept the notice to start the interview")
    engine.record_consent(candidate)
    result = _run("start", lambda: engine.start(candidate, channel=body.channel))
    return AgentReply(reply=result.text, finished=result.finished)


@router.post("/{token}/message", response_model=AgentReply)
def send_message(
    body: MessageRequest, candidate: CandidateDep, engine: EngineDep, background_tasks: BackgroundTasks
) -> AgentReply:
    result = _run("message", lambda: engine.handle_message(candidate, body.text, body.client_turn_id))
    if result.finished and not result.replayed:
        # Score after the response is sent, so the candidate doesn't wait for the judge.
        background_tasks.add_task(score_candidate_in_background, candidate.id, engine.llm, engine.settings)
    return AgentReply(reply=result.text, finished=result.finished)
