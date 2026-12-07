"""Check that the judge's evidence quotes are really the candidate's own words."""

import re

# Curly quotes and apostrophes typed by phones or written by the LLM count as straight ones.
_SAME_CHARACTERS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})


def normalize_for_match(text: str) -> str:
    """Lower case, straight quotes, single spaces, and no quote marks or dots around the ends."""
    text = " ".join(text.translate(_SAME_CHARACTERS).lower().split())
    return re.sub(r"^[\s\"'.…,]+|[\s\"'.…,]+$", "", text)


def quote_in_transcript(quote: str, candidate_turns: list[str]) -> bool:
    """True if the quote appears inside one of the candidate's turns (ignoring case and spaces)."""
    wanted = normalize_for_match(quote)
    if len(wanted) < 3:  # an empty or one-word "quote" proves nothing
        return False
    return any(wanted in normalize_for_match(turn) for turn in candidate_turns)
