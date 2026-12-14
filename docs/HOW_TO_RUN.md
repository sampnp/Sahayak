# How to run Sahayak

Everything runs on your own computer. These steps are for **Windows**; the commands work the same on macOS/Linux with `/` instead of `\` and `.venv/bin/python` instead of `.venv\Scripts\python`.

There are two ways to run it:
- [Option A: without Docker](#option-a-without-docker-recommended) (recommended; the only way voice interviews work)
- [Option B: with Docker](#option-b-with-docker) (text interviews only)

---

## What you need

| Thing | Why | Where |
|---|---|---|
| Python 3.12 | Runs the app | https://www.python.org/downloads/ (tick "Add python.exe to PATH" in the installer) |
| uv | Creates the virtual environment and installs packages quickly | In PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| Git | Gets the code | https://git-scm.com/download/win |
| A free Groq API key | The LLM (interviewer and judge) and speech-to-text | https://console.groq.com/keys (sign in, click **Create API Key**, copy it). No card needed. |
| A browser with a microphone | Voice interviews | Chrome or Edge work best. Headphones help. |
| Langfuse keys (optional) | Tracing of every LLM call | https://cloud.langfuse.com (create a project, then **Settings → API Keys**). The app works without them. |

---

## Option A: without Docker (recommended)

### 1. Get the code and install

```powershell
cd C:\projects
git clone https://github.com/sampnp/Sahayak.git sahayak
cd sahayak
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.lock
```

### 2. Add your key

```powershell
copy .env.example .env
code .env
```

In `.env`, paste your Groq key into **both** lines (the same key):

```
LLM_API_KEY=gsk_...your key...
STT_API_KEY=gsk_...your key...
```

Optional: fill in `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST`. Never commit `.env` (it's already in `.gitignore`).

### 3. Check that it works

```powershell
.venv\Scripts\python -m scripts.check_llm   # checks the key (never prints it)
.venv\Scripts\python -m pytest              # all tests, no internet or keys needed
```

### 4. Create the demo data

```powershell
.venv\Scripts\python -m scripts.seed_demo
```

This creates a recruiter (`demo@sahayak.local` / `demo12345`), a "Customer Support Executive" screening with 6 questions, and a demo candidate. It prints the candidate's interview link. Run it again any time for a fresh link: links are stored only as hashes, so the old one can't be shown again and stops working.

Optional, so the **Analytics** page has data straight away:
```powershell
.venv\Scripts\python -m scripts.seed_samples           # adds the saved eval interviews as "Sample: ..." candidates
.venv\Scripts\python -m scripts.seed_samples --remove  # deletes them again
```

### 5. Start the app (two terminals)

Terminal 1, the API:
```powershell
.venv\Scripts\python -m uvicorn sahayak.api.main:app
```
The first start creates the database (`data\sahayak.db`). API docs: http://localhost:8000/docs

Terminal 2, the dashboard:
```powershell
.venv\Scripts\python -m streamlit run dashboard/app.py
```
Dashboard: http://localhost:8501

### 6. Try it

1. **As a candidate:** open the link printed by the seed script (`http://localhost:8501/?token=...`). Accept the notice and answer by text, or click **Start voice interview** in the sidebar to talk instead.
2. **As the recruiter:** open http://localhost:8501, log in as `demo@sahayak.local` / `demo12345`, open **Candidates**, then the candidate's **Report** (scores with quotes, transcript, recording, recommendation).
3. Create your own screening on the **Screenings** page and add candidates; each gets their own link.

### Voice notes

- The first voice call downloads the Kokoro text-to-speech model (about 340 MB) into `data\models\kokoro`. To do it in advance: `.venv\Scripts\python -m scripts.download_voice_models`
- The browser asks for microphone access. It's allowed on `http://localhost` without HTTPS.
- After some voice interviews: `.venv\Scripts\python -m scripts.latency_report` prints the median and p95 response time.

---

## Option B: with Docker

Docker runs PostgreSQL, the API and the dashboard together. **Voice interviews don't work in Docker** (WebRTC audio uses random UDP ports that Docker Desktop doesn't forward); use Option A for voice.

1. Install Docker Desktop: https://www.docker.com/products/docker-desktop/ and start it.
2. Create `.env` with your key as in step 2 above.
3. Start everything:
   ```powershell
   docker compose up --build
   ```
4. In a second terminal, create the demo data:
   ```powershell
   docker compose exec api python -m scripts.seed_demo
   ```
5. Open http://localhost:8501 (dashboard) and http://localhost:8000/docs (API).

Stop with `Ctrl+C`, or `docker compose down`. Your data stays in Docker volumes; `docker compose down -v` deletes it.

---

## Evaluations (optional)

Groq's free tier allows each model 8,000 tokens a minute and 200,000 tokens a day. One simulated interview with its scoring uses roughly 15,000 to 18,000 tokens, so about 11 interviews fit in a day. The scripts pause between calls, stop cleanly at the daily limit, and continue where they left off the next time you run them. The README's results section updates itself after each run.

```powershell
.venv\Scripts\python -m evals.run --limit 7          # 7 simulated interviews, one per category (a few minutes each)
.venv\Scripts\python -m evals.run --limit 7          # run again later: continues with the next ones
.venv\Scripts\python -m evals.run --held-out         # only at the very end: the 7 held-out scenarios (D68)
.venv\Scripts\python -m evals.consistency            # score 3 transcripts 5 times each
.venv\Scripts\python -m evals.rag_eval retrieval     # free (local): does search find the right JD/FAQ piece?
.venv\Scripts\python -m evals.rag_eval answers       # ~70 small calls: right facts, correct "a recruiter will follow up"
.venv\Scripts\python -m evals.rag_eval quotes        # 5 big calls: how often the judge's first-try quotes are wrong
.venv\Scripts\python -m evals.human_agreement export # writes evals\human_labels.csv (answers to score)
.venv\Scripts\python -m streamlit run evals/label_app.py --server.port 8502   # score them at http://localhost:8502
.venv\Scripts\python -m evals.human_agreement compare # or use the button at the end of the scoring page
```

Results are written to `evals\results\` as Markdown.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `LLM_API_KEY is missing` | `.env` must be in the project folder (next to `requirements.txt`), with the key after `=` and no quotes. |
| Dashboard says "Can't reach the API" | Start the API in Terminal 1 first. |
| `429` / rate limit errors | The free tier's per-minute limit; the app retries automatically. For evals, wait and run again. |
| Voice page: "We couldn't use your microphone" | Allow the microphone in the browser's address bar (lock icon → Site settings). |
| Voice: the agent can't hear you | Check Windows sound settings for the right input device; use headphones to avoid echo. |
| `Address already in use` | Something is already on port 8000/8501. Close the other terminal, or add `--port 8001` (then set `API_BASE_URL` and `PUBLIC_API_URL` in `.env`). |
| Start fresh | Stop the app and delete the `data` folder (it holds the database, recordings and model cache). |
