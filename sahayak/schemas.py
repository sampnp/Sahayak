"""Shapes of API requests and responses (Pydantic models).

These are separate from the database tables so the API never leaks fields by accident
(for example, a password hash).
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

LanguageMode = Literal["english", "bilingual"]
Recommendation = Literal["Advance", "Review", "Not now"]


# ---------- Auth ----------
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    # Plain text, not EmailStr: login only looks the email up. (The demo account uses a
    # ".local" address, which strict email validation rejects.)
    email: str = Field(min_length=3, max_length=255)
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class RecruiterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # build from a database row
    id: int
    email: str


# ---------- Screenings ----------
class QuestionIn(BaseModel):
    text: str = Field(min_length=5)
    rubric_1: str = Field(min_length=1, description="What a weak (1) answer looks like")
    rubric_3: str = Field(min_length=1, description="What an okay (3) answer looks like")
    rubric_5: str = Field(min_length=1, description="What a strong (5) answer looks like")


class QuestionOut(QuestionIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    position: int


class ScreeningCreate(BaseModel):
    role: str = Field(min_length=2, max_length=200)
    required_skills: list[str] = Field(default_factory=list)
    questions: list[QuestionIn] = Field(min_length=5, max_length=8)
    job_description: str = Field(min_length=20)
    company_faq: str = ""
    language_mode: LanguageMode = "english"


class ScreeningOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    role: str
    required_skills: list[str]
    job_description: str
    company_faq: str
    language_mode: LanguageMode
    created_at: datetime
    questions: list[QuestionOut]


# ---------- Candidates ----------
class CandidateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    screening_id: int
    name: str
    email: str | None
    status: str
    link: str
    link_expires_at: datetime
    created_at: datetime
    recommendation: Recommendation | None = None
    has_recording: bool = False


# ---------- Reports ----------
class TurnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    speaker: Literal["agent", "candidate"]
    text: str
    question_position: int | None
    started_at: datetime


class QuestionScoreOut(BaseModel):
    position: int
    question: str
    score: int = Field(ge=1, le=5)
    quotes: list[str]
    reason: str
    verified: bool


class ReportOut(BaseModel):
    candidate_id: int
    candidate_name: str
    role: str
    status: str  # candidate status: invited | in_progress | completed | scored
    report_status: str | None  # None until the interview ends; then pending | ready | failed
    summary: str | None = None
    recommendation: Recommendation | None = None
    scores: list[QuestionScoreOut] = Field(default_factory=list)
    transcript: list[TurnOut] = Field(default_factory=list)
    has_recording: bool = False


# ---------- Candidate interview (public, identified by the link token) ----------
class ChatTurn(BaseModel):
    """What the candidate may see of the conversation: who said what. Nothing else."""

    model_config = ConfigDict(from_attributes=True)
    speaker: Literal["agent", "candidate"]
    text: str


class InterviewInfo(BaseModel):
    candidate_name: str
    role: str
    language_mode: LanguageMode
    status: str
    consent_notice: str
    consent_given: bool
    transcript: list[ChatTurn]


class StartRequest(BaseModel):
    accept_consent: bool
    channel: Literal["text", "voice"] = "text"


class MessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class AgentReply(BaseModel):
    reply: str
    finished: bool
