"""Retrieval and evidence evals (D65): the labels, the metrics and the report, with fakes only."""

from typing import Any

import pytest

from evals import rag_eval
from sahayak.config import Settings
from sahayak.db import configure_database, session_factory
from sahayak.fakes import FakeEmbedder
from sahayak.migrate import upgrade_database
from sahayak.retrieval import split_into_chunks
from scripts.seed_demo import COMPANY_FAQ, JOB_DESCRIPTION


def test_labels_are_valid_for_the_demo_screening() -> None:
    questions = rag_eval.load_questions()
    chunks = split_into_chunks(JOB_DESCRIPTION) + split_into_chunks(COMPANY_FAQ)
    assert {q["kind"] for q in questions} == {"answerable", "unanswerable"}
    assert {q["split"] for q in questions} == {"dev", "test"}
    for q in questions:
        if q["kind"] == "answerable":
            # The label must point at exactly one real JD/FAQ piece, or Hit@3 would be meaningless.
            assert sum(chunk.startswith(q["source"]) for chunk in chunks) == 1, q["question"]
            assert q["answer_has"], q["question"]
    assert len({q["question"] for q in questions}) == len(questions)


def test_retrieval_rows_rank_the_labelled_piece(settings: Settings) -> None:
    configure_database(settings.database_url)
    upgrade_database(settings.database_url)
    embedder = FakeEmbedder()
    with session_factory()() as db:
        screening = rag_eval.demo_screening(db, settings, embedder)
        rows = rag_eval.retrieval_rows(db, screening, embedder)
    assert len(rows) == len(rag_eval.load_questions())
    answerable = [r for r in rows if r["kind"] == "answerable"]
    assert {r["rank"] for r in answerable} <= {1, 2, 3, None}
    assert any(r["rank"] for r in answerable)  # the fake embedder matches shared words, so some are found
    assert all(r["rank"] is None for r in rows if r["kind"] == "unanswerable")


def row(kind: str, split: str, similarity: float, rank: int | None = 1) -> dict[str, Any]:
    return {"question": f"{kind} {similarity}", "kind": kind, "split": split, "top_similarity": similarity, "rank": rank}


def test_threshold_is_chosen_on_dev_questions_only() -> None:
    rows = [
        row("answerable", "dev", 0.70),
        row("answerable", "dev", 0.62),
        row("answerable", "test", 0.40),  # a weak test question must not lower the threshold
        row("unanswerable", "dev", 0.50, None),
        row("unanswerable", "test", 0.60, None),
    ]
    assert rag_eval.suggest_threshold(rows) == pytest.approx(0.57)
    summary = rag_eval.summarize_retrieval(rows)
    assert summary["below_threshold"]["answerable_test"] == (1, 1)
    assert summary["below_threshold"]["unanswerable_dev"] == (1, 1)
    assert summary["below_threshold"]["unanswerable_test"] == (0, 1)


def test_hit_at_1_and_hit_at_3() -> None:
    rows = [row("answerable", "dev", 0.7, 1), row("answerable", "dev", 0.7, 3), row("answerable", "dev", 0.7, None)]
    summary = rag_eval.summarize_retrieval(rows)
    assert (summary["hit_at_1"], summary["hit_at_3"], summary["answerable"]) == (1, 2, 3)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("That's a good question, and a recruiter will follow up with you on it.", True),
        ("I don't have that detail; a recruiter will get back to you on it.", True),
        ("The salary is 3.2 to 4.2 lakh per year.", False),
        ("Please ask the recruiter.", False),  # no promise that someone will follow up
    ],
)
def test_abstention_is_recognised(answer: str, expected: bool) -> None:
    assert rag_eval.abstained(answer) is expected


def test_answers_are_judged_against_the_labels() -> None:
    answerable = {"kind": "answerable", "answer_has": ["Pune", "Baner"]}
    unanswerable = {"kind": "unanswerable"}
    follow_up = "A recruiter will follow up with you on it."
    assert rag_eval.judge_answer(answerable, "The office is in Baner, Pune.", grounded=True) == "correct"
    assert rag_eval.judge_answer(answerable, follow_up, grounded=True) == "abstained"
    assert rag_eval.judge_answer(answerable, "It is in Mumbai.", grounded=False) == "wrong"
    assert rag_eval.judge_answer(answerable, "Baner, Pune, with free lunch.", grounded=False) == "made_up"
    assert rag_eval.judge_answer(unanswerable, follow_up, grounded=True) == "correct"
    # Saying "no joining bonus" is a made-up fact, even with the recruiter sentence after it.
    assert rag_eval.judge_answer(unanswerable, f"There is no joining bonus. {follow_up}", grounded=False) == "made_up"


def test_saved_quotes_are_rechecked_against_the_candidate_words() -> None:
    run = {
        "scoring": {
            "status": "ready",
            "question_scores": [{"quotes": ["listened carefully", "words I never said"]}],
        },
        "turns": [
            {"speaker": "agent", "text": "words I never said"},  # the interviewer's words don't count
            {"speaker": "candidate", "text": "I listened carefully and fixed it."},
        ],
    }
    assert rag_eval.saved_quote_check([run, {"scoring": None, "turns": []}]) == {"quotes": 2, "found": 1}


def test_first_try_counts_add_up_and_skip_old_scorings() -> None:
    scores = [
        {"quote_check": {"proposed": 2, "invalid_first_try": 1, "removed": 0}},
        {"quote_check": {"proposed": 1, "invalid_first_try": 1, "removed": 1}},
        {},  # saved before D65: no counts
    ]
    assert rag_eval.first_try_counts(scores) == {"proposed": 3, "invalid_first_try": 2, "removed": 1}


def test_report_has_every_part() -> None:
    raw = {
        "retrieval": {
            "ran_at": "2026-12-13",
            "embedding_model": "fake",
            "rows": [row("answerable", "dev", 0.7), row("unanswerable", "test", 0.5, None)],
        },
        "answers": [
            {
                "label": "before",
                "ran_at": "2026-12-13",
                "model": "m",
                "prompt_version": "p",
                "rows": [
                    {"question": "Q?", "kind": "unanswerable", "split": "dev", "answer": "a | b",
                     "grounded": True, "unsupported_claims": [], "outcome": "correct"}
                ],
            }
        ],
        "quotes": {"ran_at": "2026-12-13", "saved": {"quotes": 4, "found": 4},
                   "rescored": [{"id": "x", "proposed": 10, "invalid_first_try": 1, "removed": 0}]},
    }
    report = rag_eval.build_report(raw)
    assert "Hit@3: the right piece in the top 3 | 1/1 (100%)" in report
    assert "Correct abstention: unanswerable questions sent to a recruiter, nothing made up | 1/1 (100%)" in report
    assert "| Q? | unanswerable | correct | a / b |" in report  # a | in an answer must not break the table
    assert "NOT the candidate's words | 1/10 (10%)" in report
