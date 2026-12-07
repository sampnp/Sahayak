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

## D7. Default model and limits checked against Groq's live docs (2026-12-08)
- **Chosen:** keep `openai/gpt-oss-120b` (LLM) and `whisper-large-v3-turbo` (STT).
- **Alternatives:** `openai/gpt-oss-20b`; `llama-3.3-70b-versatile` / `llama-3.1-8b-instant` (on Groq's deprecation list); `qwen/qwen3.8-27b` (preview only).
- **Why:** both gpt-oss models have the same free-tier limits (about 30 requests/minute, 1,000/day, 8,000 tokens/minute, 200,000 tokens/day), so the stronger 120b model costs nothing extra. gpt-oss models don't support *parallel* tool calls, which is fine: the engine asks for exactly one tool call per message.
- **Note on embeddings:** `bge-small-en-v1.5` is English-only. For bilingual mode, a multilingual embedding model can be set in `EMBEDDING_MODEL` without code changes.

## D8. Database layout: one table per concept, cascade deletes
- **Chosen:** tables `recruiters`, `screenings`, `questions` (rubric in columns `rubric_1/3/5`), `candidates`, `consent_records`, `interview_sessions`, `turns`, `reports`. Per-question scores are stored as a JSON list inside `reports`.
- **Alternatives:** a separate `question_scores` table; storing the whole transcript as one JSON blob.
- **Why:** turns as rows let us save each message as it happens and query them easily. Scores are always read together with their report, so JSON keeps it simple. All child tables use `ON DELETE CASCADE` (plus ORM cascades), so "delete all data for a candidate" is one `delete`, and the test proves nothing is left behind.

## D9. Times stored as plain UTC
- **Alternatives:** timezone-aware columns.
- **Why:** SQLite drops timezone info, which causes "can't compare naive and aware datetimes" errors. Storing plain UTC everywhere (`db.utcnow()`) works the same on SQLite and PostgreSQL.

## D10. Migrations run automatically when the API starts
- **Alternatives:** asking the user to run `alembic upgrade head` by hand; `Base.metadata.create_all()`.
- **Why:** a beginner can just start the API. Alembic (not `create_all`) is still the source of truth, so later changes to tables are tracked as migration files. You can still run `alembic upgrade head` yourself.

## D11. Login: JSON body + Bearer token (JWT)
- **Alternatives:** OAuth2 password form (needs the `python-multipart` package); server-side sessions with cookies.
- **Why:** JSON is the easiest for Streamlit to send. JWTs are stateless (no session table). In Swagger (`/docs`), click **Authorize** and paste the token. Wrong email and wrong password give the same error, so nobody can probe which emails exist.

## D12. Candidate links: `secrets.token_urlsafe(32)` with an expiry date
- **Alternatives:** UUIDs; sequential ids; signed JWT links.
- **Why:** 32 random bytes (43 characters) can't be guessed, and storing the token in the database lets us expire it, look it up, and delete it with the candidate. Link format: `PUBLIC_APP_URL/interview?token=...`.

## D13. Recruiters only see their own data (404, not 403)
- **Why:** returning "not found" for someone else's screening or candidate doesn't even reveal that the id exists.
