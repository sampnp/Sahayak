"""Create and list screenings (a role with its questions, rubric, job description and FAQ)."""

from fastapi import APIRouter, status
from sqlalchemy import select

from sahayak.analytics import screening_analytics
from sahayak.api.deps import CurrentRecruiter, DbDep, get_owned_screening
from sahayak.models import Question, Screening
from sahayak.schemas import ScreeningAnalytics, ScreeningCreate, ScreeningOut

router = APIRouter(prefix="/screenings", tags=["screenings"])


@router.post("", response_model=ScreeningOut, status_code=status.HTTP_201_CREATED)
def create_screening(body: ScreeningCreate, db: DbDep, recruiter: CurrentRecruiter) -> Screening:
    screening = Screening(
        recruiter_id=recruiter.id,
        role=body.role,
        required_skills=body.required_skills,
        job_description=body.job_description,
        company_faq=body.company_faq,
        language_mode=body.language_mode,
        questions=[
            Question(position=number, **question.model_dump())
            for number, question in enumerate(body.questions, start=1)
        ],
    )
    db.add(screening)
    db.commit()
    return screening


@router.get("", response_model=list[ScreeningOut])
def list_screenings(db: DbDep, recruiter: CurrentRecruiter) -> list[Screening]:
    query = (
        select(Screening)
        .where(Screening.recruiter_id == recruiter.id)
        .order_by(Screening.created_at.desc())
    )
    return list(db.scalars(query))


@router.get("/{screening_id}", response_model=ScreeningOut)
def get_screening(screening_id: int, db: DbDep, recruiter: CurrentRecruiter) -> Screening:
    return get_owned_screening(db, screening_id, recruiter)


@router.get("/{screening_id}/analytics", response_model=ScreeningAnalytics)
def get_analytics(screening_id: int, db: DbDep, recruiter: CurrentRecruiter) -> ScreeningAnalytics:
    """Numbers across all candidates: funnel, recommendations, scores per question, timing."""
    return screening_analytics(db, get_owned_screening(db, screening_id, recruiter))
