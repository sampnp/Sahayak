"""Add candidates, list them, give new links, cancel, read and correct their report, and delete all their data."""

from datetime import timedelta
from pathlib import Path

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from sahayak.api.deps import (
    CurrentRecruiter,
    DbDep,
    SettingsDep,
    get_owned_candidate,
    get_owned_screening,
    llm_dependency,
)
from sahayak.config import Settings
from sahayak.db import utcnow
from sahayak.llm import LLM
from sahayak.models import Candidate, CandidateStatus, InterviewSession, InvalidStatusChange, Report, ScoreCorrection, Turn
from sahayak.scoring.corrections import final_recommendation, final_scores, latest_corrections
from sahayak.scoring.service import interview_config, score_candidate_in_background
from sahayak.schemas import (
    CandidateCreate,
    CandidateOut,
    CorrectionIn,
    CorrectionOut,
    QuestionScoreOut,
    ReportOut,
    TurnOut,
)
from sahayak.security import hash_link_token, new_link_token

router = APIRouter(tags=["candidates"])


def candidate_link(token: str, settings: Settings) -> str:
    """The link the recruiter sends to the candidate (opens the Streamlit interview page)."""
    # The root URL: Streamlit serves the only page it is given (the interview) at "/".
    return f"{settings.public_app_url.rstrip('/')}/?token={token}"


def recording_file(candidate: Candidate, settings: Settings) -> Path | None:
    """Full path of the candidate's recording, only if it is inside the data folder and exists."""
    if not candidate.recording_path:
        return None
    data_dir = Path(settings.data_dir).resolve()
    path = (data_dir / candidate.recording_path).resolve()
    if not path.is_relative_to(data_dir) or not path.is_file():
        return None
    return path


# Statuses in which the candidate's link still works (and can be replaced or cancelled).
ACTIVE_STATUSES = (CandidateStatus.INVITED, CandidateStatus.IN_PROGRESS)


def give_new_link(candidate: Candidate, settings: Settings) -> str:
    """Make a fresh link for the candidate and return it. Only its hash is saved; any older link stops working."""
    token = new_link_token()
    candidate.link_token_hash = hash_link_token(token)
    candidate.link_expires_at = utcnow() + timedelta(days=settings.candidate_link_expiry_days)
    return candidate_link(token, settings)


def to_candidate_out(candidate: Candidate, settings: Settings, link: str | None = None) -> CandidateOut:
    report = candidate.report
    return CandidateOut(
        id=candidate.id,
        screening_id=candidate.screening_id,
        name=candidate.name,
        email=candidate.email,
        status=candidate.status,
        link=link,
        link_expires_at=candidate.link_expires_at,
        created_at=candidate.created_at,
        cancelled_at=candidate.cancelled_at,
        recommendation=final_recommendation(report) if report and report.status == "ready" else None,
        has_recording=recording_file(candidate, settings) is not None,
    )


@router.post(
    "/screenings/{screening_id}/candidates",
    response_model=CandidateOut,
    status_code=status.HTTP_201_CREATED,
)
def add_candidate(
    screening_id: int,
    body: CandidateCreate,
    db: DbDep,
    settings: SettingsDep,
    recruiter: CurrentRecruiter,
) -> CandidateOut:
    screening = get_owned_screening(db, screening_id, recruiter)
    candidate = Candidate(screening_id=screening.id, name=body.name, email=body.email)
    link = give_new_link(candidate, settings)
    db.add(candidate)
    db.commit()
    return to_candidate_out(candidate, settings, link)  # the only time this link is shown


@router.post("/candidates/{candidate_id}/new-link", response_model=CandidateOut)
def new_candidate_link(
    candidate_id: int, db: DbDep, settings: SettingsDep, recruiter: CurrentRecruiter
) -> CandidateOut:
    """Replace a lost link. The old link stops working; an interview in progress continues with the new one."""
    candidate = get_owned_candidate(db, candidate_id, recruiter)
    if candidate.status not in ACTIVE_STATUSES:
        raise HTTPException(status_code=409, detail="This interview is finished or cancelled, so it needs no link")
    link = give_new_link(candidate, settings)
    db.commit()
    return to_candidate_out(candidate, settings, link)


@router.get("/screenings/{screening_id}/candidates", response_model=list[CandidateOut])
def list_candidates(
    screening_id: int, db: DbDep, settings: SettingsDep, recruiter: CurrentRecruiter
) -> list[CandidateOut]:
    screening = get_owned_screening(db, screening_id, recruiter)
    query = (
        select(Candidate)
        .where(Candidate.screening_id == screening.id)
        .order_by(Candidate.created_at.desc())
    )
    return [to_candidate_out(candidate, settings) for candidate in db.scalars(query)]


@router.get("/candidates/{candidate_id}", response_model=CandidateOut)
def get_candidate(
    candidate_id: int, db: DbDep, settings: SettingsDep, recruiter: CurrentRecruiter
) -> CandidateOut:
    return to_candidate_out(get_owned_candidate(db, candidate_id, recruiter), settings)


@router.get("/candidates/{candidate_id}/report", response_model=ReportOut)
def get_report(
    candidate_id: int, db: DbDep, settings: SettingsDep, recruiter: CurrentRecruiter
) -> ReportOut:
    """Transcript plus the scored report (if scoring has finished)."""
    candidate = get_owned_candidate(db, candidate_id, recruiter)
    turns = db.scalars(
        select(Turn)
        .join(InterviewSession)
        .where(InterviewSession.candidate_id == candidate.id)
        .order_by(Turn.id)
    )
    # The questions as they were asked (the snapshot), even if the screening changed later.
    questions = {item["position"]: item["text"] for item in interview_config(candidate)["questions"]}
    session = candidate.sessions[0] if candidate.sessions else None
    report = candidate.report
    ready = report is not None and report.status == "ready"
    scores = [QuestionScoreOut(question=questions.get(item["position"], ""), **item) for item in final_scores(report)] if ready else []
    return ReportOut(
        candidate_id=candidate.id,
        candidate_name=candidate.name,
        role=candidate.screening.role,
        status=candidate.status,
        report_status=report.status if report else None,
        summary=report.summary if report else None,
        recommendation=final_recommendation(report) if ready else None,
        ai_recommendation=report.recommendation if ready else None,
        scores=scores,
        corrections=[to_correction_out(correction) for correction in report.corrections] if report else [],
        transcript=[TurnOut.model_validate(turn) for turn in turns],
        has_recording=recording_file(candidate, settings) is not None,
        prompt_version=session.prompt_version if session else None,
        interview_model=session.model if session else None,
        judge_version=report.judge_version if report else None,
        judge_model=report.model if report else None,
    )


def to_correction_out(correction: ScoreCorrection) -> CorrectionOut:
    return CorrectionOut(
        id=correction.id,
        position=correction.position,
        old_score=correction.old_score,
        new_score=correction.new_score,
        reason=correction.reason,
        recruiter_email=correction.recruiter.email if correction.recruiter else None,
        created_at=correction.created_at,
    )


@router.post(
    "/candidates/{candidate_id}/corrections", response_model=CorrectionOut, status_code=status.HTTP_201_CREATED
)
def correct_score(
    candidate_id: int, body: CorrectionIn, db: DbDep, recruiter: CurrentRecruiter
) -> CorrectionOut:
    """Change one question's score, with a reason. Adds to the history; the AI's score is kept."""
    candidate = get_owned_candidate(db, candidate_id, recruiter)
    report: Report | None = candidate.report
    if report is None or report.status != "ready":
        raise HTTPException(status_code=409, detail="There is no finished report to correct yet")
    ai_scores = {item["position"]: item["score"] for item in report.question_scores}
    if body.position not in ai_scores:
        raise HTTPException(status_code=422, detail=f"The report has no question {body.position}")
    latest = latest_corrections(report).get(body.position)
    current = latest.new_score if latest else ai_scores[body.position]
    if body.new_score == current:
        raise HTTPException(status_code=422, detail=f"Question {body.position} already has score {current}")
    correction = ScoreCorrection(
        position=body.position, old_score=current, new_score=body.new_score, reason=body.reason, recruiter_id=recruiter.id
    )
    report.corrections.append(correction)
    db.commit()
    return to_correction_out(correction)


@router.get("/candidates/{candidate_id}/recording")
def get_recording(
    candidate_id: int, db: DbDep, settings: SettingsDep, recruiter: CurrentRecruiter
) -> FileResponse:
    """The voice interview audio (WAV), for the recruiter's audio player."""
    path = recording_file(get_owned_candidate(db, candidate_id, recruiter), settings)
    if path is None:
        raise HTTPException(status_code=404, detail="No recording for this candidate")
    return FileResponse(path, media_type="audio/wav", filename=f"candidate-{candidate_id}.wav")


@router.post("/candidates/{candidate_id}/rescore", status_code=status.HTTP_202_ACCEPTED)
def rescore_candidate(
    candidate_id: int,
    db: DbDep,
    settings: SettingsDep,
    recruiter: CurrentRecruiter,
    llm: Annotated[LLM, Depends(llm_dependency)],
    background_tasks: BackgroundTasks,
) -> dict[str, str]:
    """Run scoring again (for example after it failed because of a rate limit)."""
    candidate = get_owned_candidate(db, candidate_id, recruiter)
    if candidate.status not in (CandidateStatus.COMPLETED, CandidateStatus.SCORED):
        raise HTTPException(status_code=409, detail="The interview is not finished yet")
    background_tasks.add_task(score_candidate_in_background, candidate.id, llm, settings)
    return {"status": "scoring started"}


@router.post("/candidates/{candidate_id}/cancel", response_model=CandidateOut)
def cancel_candidate(
    candidate_id: int, db: DbDep, settings: SettingsDep, recruiter: CurrentRecruiter
) -> CandidateOut:
    """Stop an interview that hasn't finished: the link stops working at once.

    The transcript so far is kept (the recruiter can still read it or delete everything).
    """
    candidate = get_owned_candidate(db, candidate_id, recruiter)
    try:
        candidate.move_to(CandidateStatus.CANCELLED)
    except InvalidStatusChange as error:
        raise HTTPException(status_code=409, detail="Only interviews that haven't finished can be cancelled") from error
    for session in candidate.sessions:
        if session.ended_at is None:
            session.ended_at = utcnow()
    db.commit()
    return to_candidate_out(candidate, settings)


@router.delete("/candidates/{candidate_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_candidate(
    candidate_id: int, db: DbDep, settings: SettingsDep, recruiter: CurrentRecruiter
) -> Response:
    """Delete the candidate and everything about them: transcript, consent, report, recording."""
    candidate = get_owned_candidate(db, candidate_id, recruiter)
    recording = recording_file(candidate, settings)
    if recording is not None:
        recording.unlink()
    db.delete(candidate)  # cascades to sessions, turns, consent record and report
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
