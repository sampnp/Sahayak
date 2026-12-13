"""Shapes of API requests and responses (Pydantic models).

These are separate from the database tables so the API never leaks fields by accident
(for example, a password hash).
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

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
    link: str | None = None  # only when a link is created: we store just its hash
    link_expires_at: datetime
    created_at: datetime
    cancelled_at: datetime | None = None
    recommendation: Recommendation | None = None
    has_recording: bool = False


# ---------- Reports ----------
class SourceChunkOut(BaseModel):
    source: str  # job_description | faq
    text: str
    similarity: float


class SourcesOut(BaseModel):
    """What an answer to a role question was based on (D66). Recruiters only, never spoken."""

    used: bool  # False: nothing was similar enough, so the agent said a recruiter will follow up
    min_similarity: float
    chunks: list[SourceChunkOut]


class TurnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    speaker: Literal["agent", "candidate"]
    text: str
    question_position: int | None
    started_at: datetime
    sources: SourcesOut | None = None


class QuestionScoreOut(BaseModel):
    position: int
    question: str
    score: int = Field(ge=1, le=5)  # the final score: the recruiter's correction if there is one
    ai_score: int = Field(ge=1, le=5)  # what the AI judge gave
    corrected: bool = False
    quotes: list[str]
    reason: str
    verified: bool


class CorrectionIn(BaseModel):
    """A recruiter changes one question's score. The reason is required (D64)."""

    position: int = Field(ge=1)
    new_score: int = Field(ge=1, le=5)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1000)]


class CorrectionOut(BaseModel):
    id: int
    position: int
    old_score: int
    new_score: int
    reason: str
    recruiter_email: str | None  # None if that recruiter account was deleted
    created_at: datetime


class ReportOut(BaseModel):
    candidate_id: int
    candidate_name: str
    role: str
    status: str  # candidate status: invited | in_progress | completed | scored
    report_status: str | None  # None until the interview ends; then pending | ready | failed
    summary: str | None = None
    recommendation: Recommendation | None = None  # from the final scores (with corrections)
    ai_recommendation: Recommendation | None = None  # what the AI's scores alone suggested
    scores: list[QuestionScoreOut] = Field(default_factory=list)
    corrections: list[CorrectionOut] = Field(default_factory=list)  # the full history, oldest first
    transcript: list[TurnOut] = Field(default_factory=list)
    has_recording: bool = False
    # Traceability (D63): which prompts and models produced this interview and report.
    prompt_version: str | None = None
    interview_model: str | None = None
    judge_version: str | None = None
    judge_model: str | None = None


# ---------- Analytics (one screening, all its candidates) ----------
class QuestionStats(BaseModel):
    position: int
    text: str
    answered: int  # how many ready reports scored this question
    average_score: float | None  # None until at least one answer is scored
    score_counts: dict[int, int]  # {1: how many 1s, ..., 5: how many 5s}
    unverified: int  # scores whose quotes were not found in the transcript


class ScreeningAnalytics(BaseModel):
    screening_id: int
    role: str
    total_candidates: int
    status_counts: dict[str, int]  # invited | in_progress | completed | scored
    completion_rate: float | None  # finished / started (0-1); None if nobody started
    scored_candidates: int
    failed_reports: int
    recommendation_counts: dict[str, int]  # Advance | Review | Not now
    questions: list[QuestionStats]
    lowest_scoring_position: int | None  # the question with the lowest average score
    channel_counts: dict[str, int]  # text | voice interviews
    median_interview_minutes: float | None
    voice_turns_measured: int
    voice_latency_median_ms: int | None  # candidate stops speaking -> agent's first audio
    voice_latency_p95_ms: int | None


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
    # Optional ID the client makes for each message (for example a UUID). Sending the same ID
    # again returns the first reply instead of counting the message twice.
    client_turn_id: str | None = Field(default=None, min_length=8, max_length=64, pattern="^[A-Za-z0-9_-]+$")


class AgentReply(BaseModel):
    reply: str
    finished: bool
