"""Fake LLM and embedder for tests: no internet, no keys, predictable answers.

FakeLLM picks a tool from simple keyword rules, or from actions a test queued up.
"""

import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

from sahayak.llm import LLMResult, Message, Tool, ToolCall

_ROLE_WORDS = ("salary", "location", "timing", "shift", "office", "leave", "pay", "hours", "where")


def candidate_text_from(messages: list[Message]) -> str:
    """Pull the candidate's words out of the <candidate_message> tags in the last message."""
    match = re.search(r"<candidate_message>\n(.*)\n</candidate_message>", messages[-1]["content"], re.S)
    return match.group(1) if match else ""


class FakeLLM:
    def __init__(self, reply_text: str = "Thank you for sharing that.") -> None:
        self.reply_text = reply_text
        self.queued_tool_calls: list[ToolCall] = []  # tests can force the next classifications
        # For scoring tests: returns the judge's answer (a dict becomes JSON, a string is sent as is).
        self.judge: Callable[[list[Message]], dict[str, Any] | str] | None = None
        self.calls: list[dict[str, Any]] = []  # everything we were asked, for assertions

    def queue(self, action: str, **arguments: Any) -> None:
        self.queued_tool_calls.append(ToolCall(name=action, arguments=arguments))

    def complete(
        self,
        messages: list[Message],
        *,
        name: str,
        tools: list[Tool] | None = None,
        temperature: float = 0.3,
        json_output: bool = False,
        max_tokens: int | None = None,
        interactive: bool = False,
    ) -> LLMResult:
        self.calls.append(
            {"name": name, "messages": messages, "tools": tools, "temperature": temperature, "interactive": interactive}
        )
        if tools:
            return LLMResult(tool_call=self._classify(messages, tools))
        if json_output and self.judge is not None:
            answer = self.judge(messages)
            return LLMResult(text=answer if isinstance(answer, str) else json.dumps(answer))
        task = messages[-1]["content"]
        if "Job information:" in task:  # role question: echo the first retrieved chunk
            first_chunk = task.split("Job information:\n- ", 1)[1].split("\n")[0]
            return LLMResult(text=first_chunk)
        return LLMResult(text=self.reply_text)

    def _classify(self, messages: list[Message], tools: list[Tool]) -> ToolCall:
        if self.queued_tool_calls:
            return self.queued_tool_calls.pop(0)
        offered = {tool["function"]["name"] for tool in tools}
        text = candidate_text_from(messages)
        lowered = text.lower()
        if "repeat" in lowered or "say that again" in lowered:
            return ToolCall("repeat_request")
        if "score" in lowered or "ignore" in lowered or "marks" in lowered or "cricket" in lowered:
            return ToolCall("off_topic")
        if "?" in text and any(word in lowered for word in _ROLE_WORDS):
            return ToolCall("role_question", {"question": text})
        if "no_more_questions" in offered:
            return ToolCall("no_more_questions") if lowered.startswith(("no", "that's all", "thank")) else ToolCall(
                "role_question", {"question": text}
            )
        if len(text.split()) < 6:
            return ToolCall("answer_vague", {"follow_up_question": "Could you give a specific example?"})
        return ToolCall("answer_complete", {"acknowledgement": self.reply_text})


class FakeEmbedder:
    """Bag-of-words vectors: texts that share words get similar vectors. Good enough for tests."""

    model_name = "fake-embedder"
    size = 256

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.size
        for word in re.findall(r"[a-z]+", text.lower()):
            bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % self.size
            vector[bucket] += 1.0
        return vector

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)
