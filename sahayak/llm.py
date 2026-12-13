"""The one place that talks to the LLM.

Everything else uses the small `LLM` interface below, so tests can swap in a FakeLLM
and the provider can be changed through .env (any OpenAI-compatible endpoint).
"""

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from openai import BadRequestError, OpenAI

from sahayak import tracing
from sahayak.config import Settings, get_settings

logger = logging.getLogger(__name__)

Message = dict[str, str]  # {"role": "system" | "user" | "assistant", "content": "..."}
Tool = dict[str, Any]  # an OpenAI-style function tool definition


class LLMNotConfiguredError(RuntimeError):
    """Raised when LLM_API_KEY is missing."""


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResult:
    text: str = ""
    tool_call: ToolCall | None = None


class LLM(Protocol):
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
        """Send messages and return text, or the single tool the model called.

        name: a label for this kind of call ("classify", "reply", "score"...),
        used by tracing and by the FakeLLM in tests.
        max_tokens: overrides LLM_MAX_TOKENS for calls with long answers (scoring).
        interactive: a candidate is waiting for this answer, so use the shorter timeout and fewer retries.
        """
        ...


class OpenAICompatibleLLM:
    """Calls any OpenAI-compatible chat API (Groq by default)."""

    def __init__(self, settings: Settings) -> None:
        if settings.llm_api_key is None or not settings.llm_api_key.get_secret_value().strip():
            raise LLMNotConfiguredError("LLM_API_KEY is missing in .env")
        self.settings = settings
        # max_retries: the SDK retries 429 (rate limit), 5xx errors and timeouts with exponential backoff.
        self.client = OpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
            max_retries=settings.llm_max_retries,
            timeout=settings.llm_timeout_seconds,
        )
        # The same client with shorter limits, for calls a candidate is waiting for (D62).
        self.interactive_client = self.client.with_options(
            timeout=settings.llm_interactive_timeout_seconds,
            max_retries=settings.llm_interactive_max_retries,
        )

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
        options: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": temperature,
            # Reasoning models "think" before answering; the thinking counts toward this limit.
            "max_completion_tokens": max_tokens or self.settings.llm_max_tokens,
        }
        if self.settings.llm_reasoning_effort:
            options["reasoning_effort"] = self.settings.llm_reasoning_effort
        if tools:
            options["tools"] = tools
            options["tool_choice"] = "required"  # must call exactly one of our tools
            options["parallel_tool_calls"] = False
        if json_output:
            options["response_format"] = {"type": "json_object"}

        parameters = {key: value for key, value in options.items() if key in ("temperature", "max_completion_tokens", "reasoning_effort")}
        with tracing.generation(name, self.settings.llm_model, messages, parameters) as observation:
            response = self._create(options, self.interactive_client if interactive else self.client)
            message = response.choices[0].message
            tool_call = None
            if message.tool_calls:
                first = message.tool_calls[0]
                tool_call = ToolCall(name=first.function.name, arguments=_parse_arguments(first.function.arguments))
            result = LLMResult(text=(message.content or "").strip(), tool_call=tool_call)
            observation.update(
                output={"tool": tool_call.name, "arguments": tool_call.arguments} if tool_call else result.text,
                usage_details=_usage(response),
            )
        return result


    def _create(self, options: dict[str, Any], client: OpenAI) -> Any:
        try:
            return client.chat.completions.create(**options)
        except BadRequestError as error:
            # Found by the evals: gpt-oss models sometimes try to call a built-in tool even when we
            # offered none, and Groq rejects that answer with a 400. Each try is sampled fresh,
            # so we try once more before giving up.
            if "tools" in options or "Tool choice is none" not in str(error):
                raise
            logger.warning("The model called a tool that wasn't offered; retrying once")
            return client.chat.completions.create(**options)


def _usage(response: Any) -> dict[str, int]:
    """Token counts for tracing (empty if the provider doesn't report them)."""
    if response.usage is None:
        return {}
    return {"input": response.usage.prompt_tokens, "output": response.usage.completion_tokens}


def _parse_arguments(raw: str | None) -> dict[str, Any]:
    """Tool arguments arrive as a JSON string. Bad JSON becomes an empty dict, not a crash."""
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


@lru_cache
def _cached_llm() -> OpenAICompatibleLLM:
    return OpenAICompatibleLLM(get_settings())


def get_llm() -> LLM:
    """FastAPI dependency: the real LLM client (tests override this with a FakeLLM)."""
    return _cached_llm()
