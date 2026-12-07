"""Tracing is optional: without Langfuse it must do nothing and never break the app."""

from sahayak import tracing
from sahayak.config import Settings


def test_tracing_is_off_without_keys() -> None:
    assert Settings(_env_file=None).langfuse_enabled is False


def test_span_and_generation_are_no_ops_when_off() -> None:
    with tracing.span("interview_turn", "candidate-1", input="hi") as trace:
        trace.update(output="hello")  # must not fail
    with tracing.generation("classify", "model", [{"role": "user", "content": "hi"}], {}) as observation:
        observation.update(output="ok", usage_details={"input": 1, "output": 1})
    tracing.flush()
