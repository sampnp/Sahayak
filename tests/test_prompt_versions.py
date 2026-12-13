"""A prompt can't change without its version changing (D63).

Every interview saves PROMPT_VERSION and every report saves JUDGE_VERSION, so a result can be
traced to the exact prompts behind it. That only works if the version changes whenever the
prompts do. This test remembers a fingerprint (SHA-256) of each prompt file for its version:

    edited prompts.py or judge.py?  ->  this test fails
    bump the version in that file, then put the new version and fingerprint below.

Any edit counts, even a comment: simple and safe. Line endings are normalised, so Windows
and the Linux CI compute the same fingerprint.
"""

import hashlib
from pathlib import Path

from sahayak.config import PROJECT_ROOT
from sahayak.interview.prompts import PROMPT_VERSION
from sahayak.scoring.judge import JUDGE_VERSION

KNOWN = {
    "sahayak/interview/prompts.py": (
        "interviewer-v2",
        "7f5fa4a639a9d0334de44f39e3a5ab4926164aded51daf7ed2d12e85ffcc7e30",
    ),
    "sahayak/scoring/judge.py": (
        "judge-v2",
        "b981de78451c184c9f660fa80f6263d61b2fc2ee1066fa3b5fa559c43098aa89",
    ),
}


def fingerprint(relative_path: str) -> str:
    text = (PROJECT_ROOT / Path(relative_path)).read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(text.encode()).hexdigest()


def test_versions_change_when_prompts_change() -> None:
    current_versions = {"sahayak/interview/prompts.py": PROMPT_VERSION, "sahayak/scoring/judge.py": JUDGE_VERSION}
    for path, (version, known_fingerprint) in KNOWN.items():
        assert current_versions[path] == version, f"{path}: update KNOWN for version {current_versions[path]}"
        assert fingerprint(path) == known_fingerprint, (
            f"{path} changed. Bump its version (now {version}) and update KNOWN in this test "
            f"with the new version and fingerprint {fingerprint(path)}"
        )
