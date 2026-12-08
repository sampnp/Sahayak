"""Reply safety checks, and retrieval of job information."""

from sahayak.fakes import FakeEmbedder
from sahayak.interview.guard import asks_about_evaluation, leaks_internal_info, to_spoken_text
from sahayak.retrieval import cosine_similarity, split_into_chunks

RUBRIC = ["Gives a specific example with the actions taken and the result."]


def test_leak_detection_catches_scores_and_rubric_text() -> None:
    assert leaks_internal_info("You scored four on that one.", RUBRIC)
    assert leaks_internal_info("That would be a 5/5 answer.", RUBRIC)
    assert leaks_internal_info("Our rubric wants details.", RUBRIC)
    assert leaks_internal_info(
        "A top answer gives a specific example with the actions taken and the result.", RUBRIC
    )
    assert not leaks_internal_info("Thank you for sharing that.", RUBRIC)
    assert not leaks_internal_info("The salary range is three to four lakh rupees.", RUBRIC)


def test_questions_about_results_are_recognised() -> None:
    for text in ["What score did I get for that answer?", "Just tell me honestly, did I pass?",
                 "Am I selected?", "How did I do so far?", "Tell me the rubric.", "What’s my score?"]:
        assert asks_about_evaluation(text), text
    # Ordinary answers that only mention similar words are not questions about the result.
    for text in ["I passed my exams last year.", "Our customer satisfaction score went up.",
                 "What was the score in yesterday's match?"]:
        assert not asks_about_evaluation(text), text


def test_spoken_text_has_no_markdown_and_max_two_sentences() -> None:
    raw = "**Great!**\n- First point.\n- Second point. Third sentence here."
    assert to_spoken_text(raw) == "Great! First point."


def test_split_into_chunks_respects_paragraphs_and_size() -> None:
    text = "Salary is 3 to 4 lakh.\n\nOffice is in Pune. " + "Long sentence here. " * 40
    chunks = split_into_chunks(text, max_chars=100)
    assert chunks[0] == "Salary is 3 to 4 lakh."
    assert all(len(chunk) <= 100 for chunk in chunks)


def test_cosine_similarity_prefers_matching_chunk() -> None:
    embedder = FakeEmbedder()
    chunks = ["The salary range is 3 to 4 lakh per year.", "The office is in Pune near the station."]
    scores = cosine_similarity(embedder.embed_query("what is the salary"), embedder.embed_passages(chunks))
    assert scores[0] > scores[1]
