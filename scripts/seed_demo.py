"""Create demo data so the app works right away.

Run: .venv\\Scripts\\python -m scripts.seed_demo

Creates (only if missing):
- a demo recruiter (DEMO_RECRUITER_EMAIL / DEMO_RECRUITER_PASSWORD from settings),
- a "Customer Support Executive" screening with 6 questions, a rubric, a job description and an FAQ,
- one demo candidate, and prints their interview link.
Running it again changes nothing and prints the links again.
"""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from sahayak.api.candidates import candidate_link
from sahayak.config import Settings, get_settings
from sahayak.db import current_database_url, session_factory, utcnow
from sahayak.migrate import upgrade_database
from sahayak.models import Candidate, Question, Recruiter, Screening
from sahayak.security import hash_password, new_link_token

DEMO_ROLE = "Customer Support Executive"
DEMO_SKILLS = ["communication", "patience", "problem solving", "basic computer skills"]

JOB_DESCRIPTION = """Nimbus Home Store (a fictional online home goods store) is hiring Customer Support Executives.

You will answer customer calls, chats and emails about orders, deliveries, returns and refunds. You will use our ticketing tool to log every conversation, and work with the delivery and warehouse teams to solve problems.

We are looking for people who are patient, clear and polite, can handle upset customers calmly, and are comfortable using computers. Previous customer support or sales experience is a plus but not required. Freshers are welcome.

Required: good spoken and written English, basic computer skills, and willingness to work in shifts."""

COMPANY_FAQ = """Salary: 3.2 to 4.2 lakh rupees per year (fixed), plus a monthly performance incentive of up to 3,000 rupees.

Location: our office in Baner, Pune. This is an office-based role. Remote work is not available.

Timings: 9-hour shifts between 8 AM and 10 PM, six days a week, with one rotating weekly off. There are no night shifts.

Training: two weeks of paid training before you start taking customer calls.

Benefits: health insurance for the employee, paid leave, and a laptop provided in the office.

Languages: English is required. Hindi is helpful because many customers prefer it.

Hiring process: this first-round screening, then a role-play round with a team lead, then a short HR discussion. Most candidates hear back within one week.

Joining: we prefer candidates who can join within 30 days."""

QUESTIONS = [
    (
        "Tell me about a time you dealt with an upset or angry customer, or anyone who was upset with you. What did you do?",
        "No example, or blames the customer; no actions described.",
        "A general example with some actions, but little detail on how they calmed the person or what happened.",
        "A specific situation with clear steps (listened, stayed calm, apologised, solved or escalated) and the outcome.",
    ),
    (
        "If three customers are chatting with you at the same time, how would you manage them without making mistakes?",
        "No method, or says they would ignore some customers.",
        "Mentions handling one at a time or being quick, with little detail.",
        "A clear method: prioritising urgent issues, using templates or notes, setting expectations, double-checking details.",
    ),
    (
        "A customer asks for a refund that our policy doesn't allow. How would you respond?",
        "Would simply refuse, or would break the policy to please the customer.",
        "Explains the policy politely but offers nothing else.",
        "Empathises, explains the policy clearly, offers allowed alternatives (exchange, store credit, escalation) and keeps the customer informed.",
    ),
    (
        "Why are you interested in a customer support role?",
        "No real reason, or only about money or any job.",
        "General interest in helping people or communication, without connecting it to the role.",
        "Clear, specific motivation linked to the work (solving problems, helping customers) and their own goals or experience.",
    ),
    (
        "Tell me about a time you didn't know the answer to someone's question. What did you do?",
        "Would guess or make up an answer, or no example.",
        "Says they would ask someone, without a real example.",
        "A specific example: was honest, found the right information or person, followed up, and the person got a correct answer.",
    ),
    (
        "How comfortable are you using computers and software tools at work? Please give an example.",
        "Not comfortable and no example.",
        "Comfortable with basics (typing, email) but no specific example.",
        "A specific example of learning or using tools (ticketing, CRM, spreadsheets, billing software) and getting work done with them.",
    ),
]


def get_or_create_recruiter(db: Session, settings: Settings) -> Recruiter:
    email = settings.demo_recruiter_email.lower()
    recruiter = db.scalar(select(Recruiter).where(Recruiter.email == email))
    if recruiter is None:
        recruiter = Recruiter(email=email, password_hash=hash_password(settings.demo_recruiter_password.get_secret_value()))
        db.add(recruiter)
        db.flush()
    return recruiter


def get_or_create_screening(db: Session, recruiter: Recruiter) -> Screening:
    screening = db.scalar(select(Screening).where(Screening.recruiter_id == recruiter.id, Screening.role == DEMO_ROLE))
    if screening is None:
        screening = Screening(
            recruiter_id=recruiter.id,
            role=DEMO_ROLE,
            required_skills=DEMO_SKILLS,
            job_description=JOB_DESCRIPTION,
            company_faq=COMPANY_FAQ,
            language_mode="english",
            questions=[
                Question(position=number, text=text, rubric_1=low, rubric_3=mid, rubric_5=high)
                for number, (text, low, mid, high) in enumerate(QUESTIONS, start=1)
            ],
        )
        db.add(screening)
        db.flush()
    return screening


def get_or_create_candidate(db: Session, screening: Screening, settings: Settings) -> Candidate:
    """A fresh demo candidate if none is waiting to be interviewed."""
    candidate = db.scalar(
        select(Candidate).where(
            Candidate.screening_id == screening.id,
            Candidate.status == "invited",
            Candidate.link_expires_at > utcnow(),
        )
    )
    if candidate is None:
        candidate = Candidate(
            screening_id=screening.id,
            name="Demo Candidate",
            link_token=new_link_token(),
            link_expires_at=utcnow() + timedelta(days=settings.candidate_link_expiry_days),
        )
        db.add(candidate)
    return candidate


def seed(settings: Settings) -> str:
    """Create the demo data and return the demo candidate's link."""
    upgrade_database(current_database_url())
    with session_factory()() as db:
        recruiter = get_or_create_recruiter(db, settings)
        screening = get_or_create_screening(db, recruiter)
        candidate = get_or_create_candidate(db, screening, settings)
        db.commit()
        return candidate_link(candidate.link_token, settings)


if __name__ == "__main__":
    settings = get_settings()
    link = seed(settings)
    print("Demo data is ready.")
    print(f"  Recruiter login: {settings.demo_recruiter_email} (password from DEMO_RECRUITER_PASSWORD, default demo12345)")
    print(f"  Screening: {DEMO_ROLE} with {len(QUESTIONS)} questions")
    print(f"  Demo candidate link: {link}")
