# Learning guide

This guide explains every file, follows one request through the system, and ends with a glossary and practice interview questions. It grows each phase.

## Files so far
| File | What it does | Why it exists | Connects to |
|---|---|---|---|
| `sahayak/config.py` | Loads all settings from `.env` with defaults | One place for configuration; keys are hidden (`SecretStr`) | Everything that needs a setting |
| `scripts/check_llm.py` | Makes one tiny LLM call and checks the speech-to-text model exists | Confirms your Groq key works before building on it | `config.py`, Groq API |
| `.env.example` | Template listing every setting | You copy it to `.env` and fill in keys | `config.py` reads `.env` |
| `tests/test_config.py` | Checks the defaults and that keys never print | Safety net for configuration | `config.py` |
