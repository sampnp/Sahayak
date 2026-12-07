"""Settings load with safe defaults, even without a .env file."""

from sahayak.config import Settings


def test_defaults_work_without_env_file() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_base_url == "https://api.groq.com/openai/v1"
    assert settings.stt_model == "whisper-large-v3-turbo"
    assert settings.database_url.startswith("sqlite:///")
    assert settings.langfuse_enabled is False


def test_keys_are_hidden_when_printed() -> None:
    settings = Settings(_env_file=None, llm_api_key="secret-value-123")
    assert "secret-value-123" not in repr(settings)
    assert "secret-value-123" not in str(settings.llm_api_key)
