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


def test_lock_file_matches_requirements() -> None:
    """Every package we chose in requirements.txt is in requirements.lock with the same version (D71)."""
    import re

    from sahayak.config import PROJECT_ROOT

    def pins(name: str) -> dict[str, str]:
        found = {}
        for line in (PROJECT_ROOT / name).read_text(encoding="utf-8").splitlines():
            match = re.match(r"^([A-Za-z0-9_.-]+)(\[[^\]]*\])?==([^\s;]+)", line)
            if match:
                found[match.group(1).lower().replace("_", "-")] = match.group(3)
        return found

    chosen, locked = pins("requirements.txt"), pins("requirements.lock")
    assert chosen, "no pinned packages found in requirements.txt"
    mismatched = {name: (version, locked.get(name)) for name, version in chosen.items() if locked.get(name) != version}
    assert not mismatched, f"Regenerate requirements.lock (see its header): {mismatched}"
