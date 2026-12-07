"""Shared FastAPI dependencies: settings, database session and the logged-in recruiter."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from sahayak.config import Settings, get_settings
from sahayak.db import get_db
from sahayak.llm import LLM, LLMNotConfiguredError, get_llm
from sahayak.models import Candidate, Recruiter, Screening
from sahayak.retrieval import Embedder, get_embedder
from sahayak.security import decode_access_token

# Reads "Authorization: Bearer <token>". auto_error=False so we can return our own 401.
bearer_scheme = HTTPBearer(auto_error=False)

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[Session, Depends(get_db)]


def get_current_recruiter(
    db: DbDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Recruiter:
    """Turn the JWT in the request into a Recruiter, or reject with 401."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not logged in or session expired",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    recruiter_id = decode_access_token(credentials.credentials, settings)
    if recruiter_id is None:
        raise unauthorized
    recruiter = db.get(Recruiter, recruiter_id)
    if recruiter is None:
        raise unauthorized
    return recruiter


CurrentRecruiter = Annotated[Recruiter, Depends(get_current_recruiter)]


def get_owned_screening(db: Session, screening_id: int, recruiter: Recruiter) -> Screening:
    """Load a screening that belongs to this recruiter. Others get 404, so ids aren't leaked."""
    screening = db.get(Screening, screening_id)
    if screening is None or screening.recruiter_id != recruiter.id:
        raise HTTPException(status_code=404, detail="Screening not found")
    return screening


def get_owned_candidate(db: Session, candidate_id: int, recruiter: Recruiter) -> Candidate:
    candidate = db.get(Candidate, candidate_id)
    if candidate is None or candidate.screening.recruiter_id != recruiter.id:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return candidate


def llm_dependency() -> LLM:
    """The LLM client. Tests replace this with a FakeLLM via app.dependency_overrides."""
    try:
        return get_llm()
    except LLMNotConfiguredError as error:
        raise HTTPException(status_code=503, detail="The AI interviewer is not configured yet") from error


def embedder_dependency() -> Embedder:
    """The local embedding model. Tests replace this with a FakeEmbedder."""
    return get_embedder()
