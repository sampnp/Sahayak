"""Check that the LLM and speech-to-text keys work.

Run: python -m scripts.check_llm
It never prints a key. It only says whether each key is set and whether a call works.
"""

import sys

from openai import OpenAI

from sahayak.config import get_settings


def check_llm() -> bool:
    settings = get_settings()
    if settings.llm_api_key is None or not settings.llm_api_key.get_secret_value().strip():
        print("LLM_API_KEY is missing. Add it to the .env file in the project folder.")
        return False
    client = OpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
        max_retries=settings.llm_max_retries,
        timeout=settings.llm_timeout_seconds,
    )
    try:
        response = client.chat.completions.create(
            model=settings.llm_model,
            messages=[{"role": "user", "content": "Reply with the single word: ready"}],
            max_completion_tokens=300,  # gpt-oss models "think" first, so leave room
            reasoning_effort="low",
            temperature=0,
        )
    except Exception as error:  # show the error type and message, which never contain the key
        print(f"LLM call failed: {type(error).__name__}: {error}")
        return False
    reply = (response.choices[0].message.content or "").strip()
    print(f"LLM OK. Model {settings.llm_model} at {settings.llm_base_url} replied: {reply!r}")
    return True


def check_stt_key() -> bool:
    settings = get_settings()
    if settings.stt_api_key is None or not settings.stt_api_key.get_secret_value().strip():
        print("STT_API_KEY is missing. Add it to the .env file (the same Groq key as LLM_API_KEY).")
        return False
    client = OpenAI(api_key=settings.stt_api_key.get_secret_value(), base_url=settings.stt_base_url)
    try:
        model_ids = {model.id for model in client.models.list()}
    except Exception as error:
        print(f"STT key check failed: {type(error).__name__}: {error}")
        return False
    if settings.stt_model not in model_ids:
        print(f"STT key works, but model {settings.stt_model!r} is not available on this endpoint.")
        return False
    print(f"STT key OK. Model {settings.stt_model} is available.")
    return True


def check_langfuse() -> bool:
    """Optional: check the Langfuse keys if they are set."""
    settings = get_settings()
    if not settings.langfuse_enabled:
        print("Langfuse keys not set: tracing is off (that's fine, it's optional).")
        return True
    from langfuse import Langfuse

    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),  # type: ignore[union-attr]
        secret_key=settings.langfuse_secret_key.get_secret_value(),  # type: ignore[union-attr]
        host=settings.langfuse_host,
    )
    try:
        ok = client.auth_check()
    except Exception as error:
        print(f"Langfuse check failed: {type(error).__name__}: {error}")
        return False
    print(f"Langfuse OK at {settings.langfuse_host}." if ok else "Langfuse keys were rejected. Check them and LANGFUSE_HOST.")
    return ok


if __name__ == "__main__":
    llm_ok = check_llm()
    stt_ok = check_stt_key()
    langfuse_ok = check_langfuse()
    sys.exit(0 if (llm_ok and stt_ok and langfuse_ok) else 1)
