# Design decisions

Each entry: what was chosen, the alternatives, and why.

## D1. Project location and Python version
- **Chosen:** `C:\projects\sahayak`, with Python 3.12 installed privately by `uv` into `.venv`.
- **Alternatives:** the OneDrive Desktop folder; the system Python 3.14.
- **Why:** CLAUDE.md says to avoid OneDrive and Desktop paths (sync can lock the database and `.venv`). Voice and ML packages support 3.12 better than 3.14. `uv` installs Python without touching the system install.

## D2. Default LLM: `openai/gpt-oss-120b` on Groq
- **Alternatives:** `openai/gpt-oss-20b` (faster, weaker), `llama-3.3-70b-versatile` (shut down for free tier on 2026-08-16), `qwen/qwen3.8-27b` (preview only).
- **Why:** Groq lists it as a production model with tool-calling support and no planned deprecation, and recommends it as the replacement for the retired Llama models. It runs on Groq's free tier. Because the app uses the generic `openai` SDK, you can switch to another model by changing `LLM_MODEL` in `.env`.

## D3. Settings with pydantic-settings and `SecretStr`
- **Alternatives:** `os.environ` lookups scattered through the code; python-dotenv.
- **Why:** one typed `Settings` class lists every option with a default. `SecretStr` hides keys when printed or logged, so a stray `print(settings)` can't leak them.

## D4. Rate limits handled by the openai SDK's built-in retries
- **Alternatives:** the tenacity library; a hand-written retry loop.
- **Why:** the SDK already retries 429 and 5xx errors with exponential backoff and respects `Retry-After`. Setting `max_retries` (`LLM_MAX_RETRIES`) is enough, which means one less dependency.

## D5. Password hashing with `bcrypt` directly; JWT with `PyJWT`
- **Alternatives:** passlib (unmaintained, breaks with new bcrypt), python-jose.
- **Why:** both are small, maintained and easy to explain.

## D6. Embeddings with `fastembed` (`BAAI/bge-small-en-v1.5`)
- **Alternatives:** sentence-transformers (pulls in PyTorch, about 1 GB or more), a hosted embedding API.
- **Why:** fastembed runs ONNX models on CPU with no PyTorch, so it's the lightest install. The model is about 70 MB and downloads automatically on first use.
