"""Optional Langfuse tracing. Active only when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set.

- generation(): wraps one LLM call (prompt, reply, tokens, model, time).
- span(): wraps a bigger step (one interview turn, one scoring run) so its LLM calls are
  grouped in one trace, and traces of the same candidate share a session id.
Without keys both do nothing, so the app works the same.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sahayak.config import get_settings

logger = logging.getLogger(__name__)


class _NoOpObservation:
    """Stands in for a Langfuse observation when tracing is off."""

    def update(self, **_kwargs: Any) -> None:
        pass


@lru_cache
def get_langfuse() -> Any | None:
    """The Langfuse client, or None when tracing is off (or the SDK fails to start)."""
    settings = get_settings()
    if not settings.langfuse_enabled:
        return None
    try:
        from langfuse import Langfuse

        return Langfuse(
            public_key=settings.langfuse_public_key.get_secret_value(),  # type: ignore[union-attr]
            secret_key=settings.langfuse_secret_key.get_secret_value(),  # type: ignore[union-attr]
            host=settings.langfuse_host,
        )
    except Exception:  # tracing must never break the app
        logger.exception("Langfuse could not start; tracing is off")
        return None


@contextmanager
def span(name: str, session_id: str | None = None, input: Any = None) -> Iterator[Any]:
    """Group the LLM calls inside this block into one trace."""
    client = get_langfuse()
    if client is None:
        yield _NoOpObservation()
        return
    from langfuse import propagate_attributes

    with client.start_as_current_observation(name=name, as_type="span", input=input) as observation:
        with propagate_attributes(session_id=session_id, trace_name=name):
            yield observation


@contextmanager
def generation(name: str, model: str, messages: list[dict[str, str]], parameters: dict[str, Any]) -> Iterator[Any]:
    """Record one LLM call. Call .update(output=..., usage_details=...) on what this yields."""
    client = get_langfuse()
    if client is None:
        yield _NoOpObservation()
        return
    with client.start_as_current_observation(
        name=name, as_type="generation", model=model, input=messages, model_parameters=parameters
    ) as observation:
        yield observation


def flush() -> None:
    """Send buffered traces now. Scripts call this before exiting."""
    client = get_langfuse()
    if client is not None:
        client.flush()
