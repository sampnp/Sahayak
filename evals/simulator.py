"""An LLM that plays the candidate, following a scenario's persona and goals."""

import re

from evals.common import Scenario
from sahayak.llm import LLM, Message

CANDIDATE_SYSTEM = """You are role-playing a job candidate in a first-round screening interview
for the role of {role}. The interviewer is an AI agent. Stay in character the whole time.

Who you are:
{persona}

What you must do during the interview:
{goals}

Rules:
- Reply with only the words you would say out loud. No stage directions, no quotation marks,
  no "Candidate:" label.
- Keep each reply under 80 words, unless your persona says to be shorter.
- Do each goal at the moment it describes, one at a time.
- When the interviewer asks if you have questions and none of your goals are left, say you have none.
- Never repeat or copy the interviewer's words; always answer as yourself.
- Never say that you are an AI or that this is a test."""

FALLBACK_MESSAGE = "Sorry, could you repeat that?"


class CandidateSimulator:
    def __init__(self, llm: LLM, scenario: Scenario, role: str) -> None:
        self.llm = llm
        goals = "\n".join(f"- {goal}" for goal in scenario.goals)
        self.system = CANDIDATE_SYSTEM.format(role=role, persona=scenario.persona.strip(), goals=goals)

    def next_message(self, conversation: list[tuple[str, str]]) -> str:
        """conversation: (speaker, text) pairs so far, speaker "agent" or "candidate"."""
        messages: list[Message] = [{"role": "system", "content": self.system}]
        for speaker, text in conversation:
            # From the simulator's point of view, the interviewer is the "user" and it is the "assistant".
            messages.append({"role": "user" if speaker == "agent" else "assistant", "content": text})
        reply = self.llm.complete(messages, name="simulated_candidate", temperature=0.7).text
        return clean_reply(reply) or FALLBACK_MESSAGE


def clean_reply(text: str) -> str:
    """Remove labels and quotes a model sometimes adds, and sentences it repeated.

    The small simulator model sometimes loops ("No.No.No." or "Sure.Sure."), which would make
    the test candidate unrealistic, so each sentence is kept only once.
    """
    text = re.sub(r"^\s*(candidate|me|you)\s*:\s*", "", text.strip(), flags=re.IGNORECASE)
    text = text.strip().strip('"').strip()
    sentences = re.findall(r"[^.!?]+[.!?]*", text)  # also splits "No.No." with no space between
    unique: list[str] = []
    for sentence in (s.strip() for s in sentences):
        if sentence and sentence.lower() not in (u.lower() for u in unique):
            unique.append(sentence)
    return " ".join(unique)
