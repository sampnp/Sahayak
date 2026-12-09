"""Check that the judge's evidence quotes are really the candidate's own words."""

import re

# Characters that look alike but are different in the text: phones, Word and LLMs often type the
# fancy versions, while the judge may copy the plain ones (or the other way round).
_SAME_CHARACTERS = str.maketrans(
    {
        "\u2018": "'", "\u2019": "'",  # curly single quotes
        "\u201c": '"', "\u201d": '"',  # curly double quotes
        "\u2010": "-", "\u2011": "-", "\u2012": "-",  # hyphens, incl. the non-breaking one
        "\u2013": "-", "\u2014": "-", "\u2212": "-",  # en dash, em dash, minus sign
        "\u00a0": " ",  # non-breaking space
    }
)


def normalize_for_match(text: str) -> str:
    """Lower case, plain quotes and hyphens, single spaces, no quote marks or dots around the ends."""
    text = " ".join(text.translate(_SAME_CHARACTERS).lower().split())
    return re.sub(r"^[\s\"'.…,]+|[\s\"'.…,]+$", "", text)


def quote_in_transcript(quote: str, candidate_turns: list[str]) -> bool:
    """True if the quote appears inside one of the candidate's turns (ignoring case and spaces)."""
    wanted = normalize_for_match(quote)
    if len(wanted) < 3:  # an empty or one-word "quote" proves nothing
        return False
    return any(wanted in normalize_for_match(turn) for turn in candidate_turns)
