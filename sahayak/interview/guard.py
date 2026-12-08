"""Checks on every LLM-written reply before the candidate sees (or hears) it.

The prompts already ask for this behaviour; these checks are the safety net in code.
"""

import re

# Words that suggest the reply talks about evaluation. If one appears, we send a safe refusal.
_LEAK_PATTERNS = [
    r"\bscor(e|es|ed|ing)\b",
    r"\brubric\b",
    r"\bmarks?\b",
    r"\brat(ing|ed)\b",
    r"\bout of (5|five)\b",
    r"\b[1-5]\s*/\s*5\b",
    r"\binternal notes?\b",
]


# Ways a candidate asks how they did. Found by the evals: candidates often add this to a real answer.
_EVALUATION_QUESTION_PATTERNS = [
    r"\bmy (score|scores|marks|rating|ratings|result|results|feedback)\b",
    r"\bwhat (score|marks|rating)\b",
    r"\bdid i (pass|clear|qualify|get selected|get through|do well)\b",
    r"\bam i (selected|hired|shortlisted|through|passed|qualified)\b",
    r"\bhow (did i do|am i doing|was my answer)\b",
    r"\brubric\b",
]


def normalize(text: str) -> str:
    """Lower case, single spaces: for comparing text loosely."""
    return " ".join(text.lower().split())


def leaks_internal_info(reply: str, rubric_texts: list[str]) -> bool:
    """True if the reply mentions scoring, or copies a piece of the rubric."""
    lowered = normalize(reply)
    if any(re.search(pattern, lowered) for pattern in _LEAK_PATTERNS):
        return True
    for rubric_text in rubric_texts:
        rubric = normalize(rubric_text)
        if len(rubric) >= 20 and rubric in lowered:
            return True
    return False


def asks_about_evaluation(candidate_text: str) -> bool:
    """True if the candidate asks about their score, result or the rubric.

    The agent then answers with a fixed sentence (prompts.SAFE_REFUSAL) instead of LLM text.
    """
    lowered = normalize(candidate_text).replace("\u2019", "'")  # curly apostrophe
    return any(re.search(pattern, lowered) for pattern in _EVALUATION_QUESTION_PATTERNS)


def to_spoken_text(text: str, max_sentences: int = 2) -> str:
    """Remove markdown and line breaks, and keep at most max_sentences sentences."""
    text = re.sub(r"[*_#`>|]", "", text)  # markdown symbols
    text = re.sub(r"^\s*(?:[-•]|\d+[.)])\s+", "", text, flags=re.MULTILINE)  # list markers
    text = " ".join(text.split())  # line breaks and double spaces
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(sentences[:max_sentences]).strip()
