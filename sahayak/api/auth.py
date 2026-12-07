"""Recruiter sign-up and login."""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from sahayak.api.deps import CurrentRecruiter, DbDep, SettingsDep
from sahayak.models import Recruiter
from sahayak.schemas import LoginRequest, RecruiterOut, RegisterRequest, TokenResponse
from sahayak.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=RecruiterOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: DbDep) -> Recruiter:
    email = body.email.lower()
    if db.scalar(select(Recruiter).where(Recruiter.email == email)) is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    recruiter = Recruiter(email=email, password_hash=hash_password(body.password))
    db.add(recruiter)
    db.commit()
    return recruiter


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: DbDep, settings: SettingsDep) -> TokenResponse:
    recruiter = db.scalar(select(Recruiter).where(Recruiter.email == body.email.lower()))
    # Same message for "no such email" and "wrong password", so attackers can't find emails.
    if recruiter is None or not verify_password(body.password, recruiter.password_hash):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return TokenResponse(access_token=create_access_token(recruiter.id, settings))


@router.get("/me", response_model=RecruiterOut)
def me(recruiter: CurrentRecruiter) -> Recruiter:
    return recruiter
