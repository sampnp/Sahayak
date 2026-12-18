"""Database tables (SQLAlchemy ORM classes).

Deleting a candidate cascades to their sessions, turns, consent record and report,
so "delete all data for a candidate" is a single delete.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sahayak.db import Base, utcnow


class CandidateStatus(StrEnum):
    INVITED = "invited"  # link created, not opened yet
    IN_PROGRESS = "in_progress"  # interview started
    COMPLETED = "completed"  # interview finished, report being written
    SCORED = "scored"  # report is ready
    CANCELLED = "cancelled"  # the recruiter stopped the interview; the link no longer works


# The candidate lifecycle in one place: which status may follow which. Anything else is refused,
# so, for example, a cancelled interview can't be restarted and a finished one can't be cancelled.
#   invited -> in_progress -> completed -> scored
#      \------------\-> cancelled
STATUS_CHANGES: dict[str, set[str]] = {
    CandidateStatus.INVITED: {CandidateStatus.IN_PROGRESS, CandidateStatus.CANCELLED},
    CandidateStatus.IN_PROGRESS: {CandidateStatus.COMPLETED, CandidateStatus.CANCELLED},
    CandidateStatus.COMPLETED: {CandidateStatus.SCORED},
    CandidateStatus.SCORED: {CandidateStatus.SCORED},  # scoring again replaces the report
    CandidateStatus.CANCELLED: set(),
}


class InvalidStatusChange(Exception):
    """A status change the lifecycle doesn't allow (for example cancelling a finished interview)."""


class Recruiter(Base):
    __tablename__ = "recruiters"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    screenings: Mapped[list["Screening"]] = relationship(
        back_populates="recruiter", cascade="all, delete-orphan"
    )


class Screening(Base):
    __tablename__ = "screenings"

    id: Mapped[int] = mapped_column(primary_key=True)
    recruiter_id: Mapped[int] = mapped_column(ForeignKey("recruiters.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(200))
    required_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    job_description: Mapped[str] = mapped_column(Text)
    company_faq: Mapped[str] = mapped_column(Text, default="")
    language_mode: Mapped[str] = mapped_column(String(20), default="english")  # english | bilingual
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    recruiter: Mapped[Recruiter] = relationship(back_populates="screenings")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="screening", cascade="all, delete-orphan", order_by="Question.position"
    )
    candidates: Mapped[list["Candidate"]] = relationship(
        back_populates="screening", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["DocumentChunk"]] = relationship(cascade="all, delete-orphan")

    def snapshot(self) -> dict[str, Any]:
        """Everything an interview depends on, saved when it starts, so later changes can't alter it (D63)."""
        return {
            "role": self.role,
            "required_skills": list(self.required_skills),
            "job_description": self.job_description,
            "company_faq": self.company_faq,
            "language_mode": self.language_mode,
            "questions": [
                {
                    "position": question.position,
                    "text": question.text,
                    "rubric_1": question.rubric_1,
                    "rubric_3": question.rubric_3,
                    "rubric_5": question.rubric_5,
                }
                for question in self.questions
            ],
        }


class Question(Base):
    """One interview question with its scoring rubric (what a 1, 3 and 5 answer looks like)."""

    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    screening_id: Mapped[int] = mapped_column(ForeignKey("screenings.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)  # 1, 2, 3 ... order in the interview
    text: Mapped[str] = mapped_column(Text)
    rubric_1: Mapped[str] = mapped_column(Text)
    rubric_3: Mapped[str] = mapped_column(Text)
    rubric_5: Mapped[str] = mapped_column(Text)

    screening: Mapped[Screening] = relationship(back_populates="questions")


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    screening_id: Mapped[int] = mapped_column(ForeignKey("screenings.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # SHA-256 of the hard-to-guess token in the candidate's link (the token acts as their password
    # for the interview). The token itself is never stored, so the link is shown only once.
    link_token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    link_expires_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default=CandidateStatus.INVITED)
    # Path to the voice recording, relative to the data folder. Empty for text interviews.
    recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    screening: Mapped[Screening] = relationship(back_populates="candidates")
    sessions: Mapped[list["InterviewSession"]] = relationship(
        back_populates="candidate", cascade="all, delete-orphan"
    )
    consent: Mapped["ConsentRecord | None"] = relationship(
        back_populates="candidate", cascade="all, delete-orphan"
    )
    report: Mapped["Report | None"] = relationship(
        back_populates="candidate", cascade="all, delete-orphan"
    )

    def move_to(self, status: CandidateStatus) -> None:
        """Change the status, only if the lifecycle allows it."""
        if status not in STATUS_CHANGES[CandidateStatus(self.status)]:
            raise InvalidStatusChange(f"Can't change an interview from {self.status} to {status}")
        self.status = status
        if status == CandidateStatus.CANCELLED:
            self.cancelled_at = utcnow()


class ConsentRecord(Base):
    """Proof that the candidate accepted the notice (AI interviewer, recording, human decides)."""

    __tablename__ = "consent_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), unique=True
    )
    notice_version: Mapped[str] = mapped_column(String(20))
    accepted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    candidate: Mapped[Candidate] = relationship(back_populates="consent")


class InterviewSession(Base):
    """One run of the interview. Stores where the state machine is."""

    __tablename__ = "interview_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(10), default="text")  # text | voice
    state: Mapped[str] = mapped_column(String(30))
    question_index: Mapped[int] = mapped_column(Integer, default=0)  # 0-based current question
    follow_up_used: Mapped[bool] = mapped_column(Boolean, default=False)  # for current question
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Saved at the start (D63): the screening as it was (Screening.snapshot), the prompt version and
    # the model. Empty for interviews from before snapshots existed.
    config_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)

    candidate: Mapped[Candidate] = relationship(back_populates="sessions")
    turns: Mapped[list["Turn"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="Turn.id"
    )


class Turn(Base):
    """One message in the conversation, from the agent or the candidate."""

    __tablename__ = "turns"
    # The database itself refuses the same client message twice in one interview (idempotency).
    __table_args__ = (UniqueConstraint("session_id", "client_turn_id", name="uq_turns_session_client_turn"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"))
    speaker: Mapped[str] = mapped_column(String(10))  # agent | candidate
    text: Mapped[str] = mapped_column(Text)
    # Which question (1-based position) this turn belongs to, if any. Used for scoring.
    question_position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # For candidate turns: how the LLM classified the message (answer_complete, repeat, ...).
    action: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Candidate turns: the ID the browser gave this message. If the same message arrives again
    # (a retry after a timeout, a double click), we return the reply we already gave.
    client_turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Agent answers to role questions: the JD/FAQ pieces looked at, for the recruiter (D66).
    # {"used": bool, "min_similarity": float, "chunks": [{"source", "text", "similarity"}]}
    sources: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Voice only: time from end of speech to first agent audio, split by step (milliseconds).
    latency_stt_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_llm_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_tts_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_total_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Voice only, measured in the candidate's browser (D67): from the moment their microphone
    # went quiet to the moment the agent's voice was audible. What the candidate really waits.
    latency_browser_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Voice candidate turns only (D77): how many times the agent ended this answer too early (the
    # candidate kept talking and the parts were joined, D73), and in how many of those the agent's
    # voice had already started. 0 = measured, no cut-off; None = text, or before D77.
    cut_offs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cut_offs_heard: Mapped[int | None] = mapped_column(Integer, nullable=True)

    session: Mapped[InterviewSession] = relationship(back_populates="turns")


class Report(Base):
    """The LLM-as-judge result for one candidate."""

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | ready | failed
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommendation: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # One entry per question: {"position", "score", "quotes", "reason", "verified"}.
    question_scores: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Which judge (JUDGE_VERSION) and model wrote this report (D63).
    judge_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # LLM calls the judge needed for valid JSON (D77): 1 = valid first time, 2 = only after the
    # retry. A judge that failed both times leaves the report "failed" with a JudgeError.
    judge_format_attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    candidate: Mapped[Candidate] = relationship(back_populates="report")
    corrections: Mapped[list["ScoreCorrection"]] = relationship(
        back_populates="report", cascade="all, delete-orphan", order_by="ScoreCorrection.id"
    )


class ScoreCorrection(Base):
    """A recruiter's change to one question's score, with the reason (D64).

    Rows are only ever added, never edited, so together they are the audit history: who changed
    what, from which score to which, why, and when. The AI's own scores stay in Report.question_scores.
    """

    __tablename__ = "score_corrections"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)  # which question (1-based)
    old_score: Mapped[int] = mapped_column(Integer)  # the score just before this change
    new_score: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    # SET NULL: deleting a recruiter account keeps the history (shown as "deleted account").
    recruiter_id: Mapped[int | None] = mapped_column(ForeignKey("recruiters.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    report: Mapped[Report] = relationship(back_populates="corrections")
    recruiter: Mapped[Recruiter | None] = relationship()


class DocumentChunk(Base):
    """A small piece of a screening's job description or FAQ, with its embedding vector.

    Used to answer the candidate's questions about the role (retrieval).
    """

    __tablename__ = "document_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    screening_id: Mapped[int] = mapped_column(
        ForeignKey("screenings.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(20))  # job_description | faq
    text: Mapped[str] = mapped_column(Text)
    # The vector as a JSON list of floats. Simple, works on SQLite and PostgreSQL alike.
    embedding: Mapped[list[float]] = mapped_column(JSON)
    embedding_model: Mapped[str] = mapped_column(String(200))
