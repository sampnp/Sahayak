# CLAUDE.md: Sahayak

## About this project
Sahayak is my portfolio project: an AI agent that runs first-round candidate screening interviews (text first, then voice in the browser) and writes evidence-based reports for recruiters. I'm a fresher, and I must be able to explain every part of it in job interviews.

## Rules (always follow)
1. Simple, readable code: small files, clear names, type hints, short comments that explain why. No clever tricks.
2. Work phase by phase. After each phase, run the tests, fix failures, and make a git commit with a clear message.
3. 100% free: only free tiers and free local open-source models. No paid services, and no trials that need a card.
4. Never use the Anthropic/Claude API or any Claude model inside the app. Claude Code is only for writing the code.
5. No hosting, no deployment, no cloud accounts. Everything runs on my computer. Commit in small, separate steps (so the history shows how the project was built) and push each commit to my GitHub repo https://github.com/sampnp/Sahayak (remote `origin`, branch `main`). Never add a Claude/AI co-author line or any AI attribution to commits: I am the only author.
6. Secrets live only in .env in the project root. Never open, print or commit .env. Never put keys in code, logs or system environment variables. .env must be in .gitignore before the first commit.
7. When a key is needed, stop and tell me exactly what to do: which website, where to click, and which line in .env to paste it into. Then wait until I type "done" (or "skip" for optional keys).
8. If something must be installed outside Python (a system program, or a model that doesn't download automatically), stop and tell me exactly what to download and how to install it on Windows.
9. Don't guess library APIs. If something behaves unexpectedly, check the installed version's docs or source code.
10. Record every important choice in docs/DECISIONS.md (what, alternatives, why). Keep docs/LEARNING.md updated so a beginner can understand every file.
11. Free-tier friendly: retry with backoff on rate-limit (429) errors, add short pauses in batch scripts, and keep LLM calls to the minimum needed.

## My setup
- Windows, VS Code, Python 3.12, Git. Docker may not be installed: still write the Docker files, but never require Docker to run the app.
- Project folder: C:\projects\sahayak. I uninstalled OneDrive, so never use OneDrive or Desktop paths.

## Keys (.env in the project root)
- LLM_API_KEY and STT_API_KEY: my Groq key (the same key in both lines).
- LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST: optional. The app must work without them.

## Tech stack
Python 3.12, FastAPI, Pydantic v2 with pydantic-settings, SQLAlchemy 2.0 with Alembic (SQLite locally, PostgreSQL in Docker), JWT auth, Streamlit, the openai SDK pointed at Groq's OpenAI-compatible API, local embeddings for retrieval, Langfuse (optional), Pipecat for voice with Groq Whisper speech-to-text and a free local text-to-speech model, pytest with a FakeLLM, Docker with docker-compose, GitHub Actions for tests.

## Commands
Run from C:\projects\sahayak. The virtual environment is .venv (Python 3.12, created with uv).
- Install: `uv pip install --python .venv\Scripts\python.exe -r requirements.lock` (exact versions; after changing requirements.txt, regenerate the lock: see its header)
- Check LLM key: `.venv\Scripts\python -m scripts.check_llm`
- Real-model smoke test (needs the key, not in CI): `.venv\Scripts\python -m scripts.smoke_test`
- Tests: `.venv\Scripts\python -m pytest`
- Run the API: `.venv\Scripts\python -m uvicorn sahayak.api.main:app --reload` (docs at http://localhost:8000/docs)
- Run the dashboard (second terminal): `.venv\Scripts\python -m streamlit run dashboard/app.py` (http://localhost:8501)
- Demo data: `.venv\Scripts\python -m scripts.seed_demo`
- Sample candidates for Analytics (from saved evals): `.venv\Scripts\python -m scripts.seed_samples` (`--remove` to delete)
- Voice model (optional, also auto-downloads): `.venv\Scripts\python -m scripts.download_voice_models`
- Voice latency report: `.venv\Scripts\python -m scripts.latency_report`
- Reliability of real interviews (repetition, interruptions, judge output validity): `.venv\Scripts\python -m scripts.reliability_report`
- Evals (simulated interviews, resumable): `.venv\Scripts\python -m evals.run --limit 5`; held-out set only at the very end: `... evals.run --held-out`
- Scorer consistency: `.venv\Scripts\python -m evals.consistency`
- Retrieval and evidence evals: `.venv\Scripts\python -m evals.rag_eval retrieval` (free), `... answers`, `... quotes`
- Human agreement: `.venv\Scripts\python -m evals.human_agreement export`, score on `.venv\Scripts\python -m streamlit run evals/label_app.py --server.port 8502`, then `... compare` (or the page's button)
