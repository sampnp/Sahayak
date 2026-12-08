# Learning guide

This guide explains every file, follows one request through the system, and ends with a glossary and practice interview questions. It grows each phase.

## Files so far
| File | What it does | Why it exists | Connects to |
|---|---|---|---|
| `sahayak/config.py` | Loads all settings from `.env` with defaults | One place for configuration; keys are hidden (`SecretStr`) | Everything that needs a setting |
| `sahayak/db.py` | Creates the database engine and sessions; `Base` class for tables; `utcnow()` | One place that knows how to talk to the database (SQLite or PostgreSQL) | `models.py`, API, migrations |
| `sahayak/models.py` | The database tables as Python classes (ORM) | Lets us work with rows as objects instead of writing SQL | `db.py`, API, migrations |
| `sahayak/security.py` | Password hashing (bcrypt), JWT login tokens, random candidate link tokens | Keeps all security code small and in one place | `api/auth.py`, `api/deps.py`, `api/candidates.py` |
| `sahayak/migrate.py` | Runs Alembic migrations from Python code | The API calls it at startup so the tables always exist | `alembic.ini`, `migrations/` |
| `alembic.ini`, `migrations/env.py` | Alembic settings; tells Alembic which database and tables | Migrations = version control for the database structure | `config.py`, `models.py` |
| `migrations/versions/*.py` | One file per database change (first one creates all tables) | Lets an existing database be upgraded safely | Alembic |
| `sahayak/schemas.py` | Pydantic shapes of API requests/responses, with validation (e.g. 5 to 8 questions) | Separates "what the API shows" from "what the database stores" | API routers |
| `sahayak/api/main.py` | Creates the FastAPI app, runs migrations at startup, adds the routers | The entry point: `uvicorn sahayak.api.main:app` | All routers |
| `sahayak/api/deps.py` | Shared dependencies: DB session, settings, "who is logged in", ownership checks | Avoids repeating the same checks in every endpoint | All routers |
| `sahayak/api/auth.py` | `/auth/register`, `/auth/login`, `/auth/me` | Recruiter accounts | `security.py`, `models.Recruiter` |
| `sahayak/api/screenings.py` | Create, list and get screenings with their questions and rubric | The recruiter defines what the interview asks | `models.Screening`, `models.Question` |
| `sahayak/api/candidates.py` | Add/list candidates with links, get a report, delete all candidate data | The recruiter's candidate workflow | `models.Candidate`, `Report`, `Turn` |
| `sahayak/llm.py` | The only code that calls the LLM: `complete()` returns text or one tool call | Swap providers via `.env`; tests swap in a FakeLLM | Groq (OpenAI-compatible API), the engine |
| `sahayak/fakes.py` | `FakeLLM` (keyword rules or queued tool calls) and `FakeEmbedder` (bag of words) | Tests run offline, fast and predictable | Tests |
| `sahayak/retrieval.py` | Splits job description/FAQ into chunks, embeds them locally (fastembed), finds the most similar chunks | Answers role questions only from real job info (RAG) | `models.DocumentChunk`, engine |
| `sahayak/interview/state_machine.py` | Phases, actions, and `next_step()`: the interview order and the one-follow-up rule | The code, not the LLM, decides what happens next | Engine, tests |
| `sahayak/interview/tools.py` | The tool definitions the LLM uses to classify a message | Tool calling gives a fixed, checkable label instead of free text | Engine, `llm.py` |
| `sahayak/interview/prompts.py` | Consent notice, greeting/closing templates, system prompts and task prompts | All wording in one place, easy to review | Engine, API |
| `sahayak/interview/guard.py` | Cleans replies for speech and blocks score/rubric leaks | A safety net in code, not just in the prompt | Engine |
| `sahayak/interview/engine.py` | Runs one interview: start, handle a message (classify → state machine → reply), save turns | Single place for interview logic (text now, voice later) | All of the above, database |
| `sahayak/api/interview.py` | `GET /interview/{token}`, `POST .../start`, `POST .../message` | The candidate's chat API; the link token is the only "login" | Engine |
| `tests/test_state_machine.py` | Order, follow-up limit, fallbacks, force close | Proves the rules without any LLM | State machine |
| `tests/test_interview_api.py` | Full interview through the API with the FakeLLM; consent, repeat, off-topic, role questions, leaks, expired links | Proves the whole text flow | API, engine |
| `tests/test_guard_and_retrieval.py` | Leak detection, spoken-text cleanup, chunking, cosine similarity | Proves the helpers | Guard, retrieval |
| `sahayak/scoring/quotes.py` | Checks a quote really appears in the candidate's words (ignoring case and spaces) | Evidence must be real, not invented by the LLM | Judge |
| `sahayak/scoring/judge.py` | LLM-as-judge: prompt, Pydantic validation, retries, quote check, recommendation rule | Turns a transcript into scores with evidence | `llm.py`, `quotes.py` |
| `sahayak/scoring/service.py` | Groups turns by question, runs the judge, saves the `Report`; background-task entry point | Connects scoring to the database and the API | Judge, models, `api/interview.py` |
| `tests/test_scoring.py` | Quote checker, recommendation rule, judge retries, unverified scores, report flow | Proves scoring is safe even when the LLM misbehaves | Scoring |
| `dashboard/app.py` | Streamlit entry point: shows the interview page for `?token=` links, otherwise login or recruiter pages | One app for recruiters and candidates | `views/*`, `navigation.py` |
| `dashboard/api_client.py` | `call()` sends HTTP requests to the API and turns errors into readable messages | The dashboard only talks to the API, never to the database | FastAPI backend |
| `dashboard/navigation.py` | Remembers the page objects so one page can open another | `st.switch_page` needs the page object | `app.py`, views |
| `dashboard/views/login.py` | Log in / create account; stores the JWT in `st.session_state` | Recruiter access | `/auth/*` |
| `dashboard/views/screenings.py` | List screenings, create one (questions + 1/3/5 rubric, JD, FAQ, language) | Recruiter sets up the interview | `/screenings` |
| `dashboard/views/candidates.py` | Add candidates, copy links, see status and suggestion | Recruiter's candidate dashboard | `/screenings/{id}/candidates` |
| `dashboard/views/report.py` | Summary, scores with quotes (unverified badge), transcript, audio, delete | Evidence-based review; final decision stays with the recruiter | `/candidates/{id}/report`, `/recording`, `DELETE` |
| `dashboard/views/interview.py` | Candidate page: consent notice, then chat | The candidate experience (text) | `/interview/{token}` endpoints |
| `sahayak/tracing.py` | Optional Langfuse tracing: `generation()` per LLM call, `span()` per turn/scoring run | See exactly what the LLM was asked and answered, and how long it took | `llm.py`, engine, scoring |
| `scripts/seed_demo.py` | Creates the demo recruiter, the Customer Support Executive screening and a demo candidate link | The demo works right away | Database |
| `Dockerfile`, `docker-compose.yml`, `.dockerignore` | Container setup: API + dashboard + PostgreSQL | Run everything with one command (optional) | Whole app |
| `.github/workflows/tests.yml` | Runs pytest on GitHub for every push | Catches broken code automatically | Tests |
| `tests/test_seed.py`, `tests/test_tracing.py` | Seed works and is repeatable; tracing is a no-op without keys | Safety nets | Seed, tracing |
| `sahayak/voice/bot.py` | Builds the Pipecat pipeline for one candidate and runs it; saves latency, the recording, then starts scoring | The voice "glue": audio in → text → engine → speech out | Pipecat, engine, database |
| `sahayak/voice/interview_processor.py` | Custom Pipecat processor: collects transcripts, calls the engine at the end of the turn, speaks the reply sentence by sentence, ends the call | Interview logic stays in one place (the engine) | Engine (via bot.py), TTS |
| `sahayak/voice/latency.py` | Timestamps each step of a turn and computes STT / LLM / TTS / total milliseconds | Measures how fast the voice agent responds | Interview processor |
| `sahayak/voice/speech.py` | Picks the speech-to-text model, URL and language for English or bilingual screenings | Lets a custom Hinglish model plug in via `.env` | `bot.py` |
| `sahayak/voice/recording.py` | Writes the recorded audio to a WAV file | The recruiter can listen to the interview | `bot.py` |
| `sahayak/api/voice.py` | `GET /voice/{token}` (the voice page), `POST /voice/{token}/session`, `POST /voice/sessions/{id}/offer` | Serves the candidate's voice page and connects its WebRTC call to our pipeline, tied to the candidate | `bot.py` |
| `sahayak/voice/static/voice.html`, `voice.css` | The candidate's voice page: tips, Start / End call, status line, conversation | A simple page that looks like part of Sahayak, not a developer tool | `voice.js` |
| `sahayak/voice/static/voice.js` | Gets the microphone, opens the WebRTC call, shows who is speaking, reloads the conversation | The browser side of the voice interview, in plain JavaScript with no build step | `api/voice.py`, `api/interview.py` |
| `scripts/download_voice_models.py` | Downloads the Kokoro voice model ahead of time | First voice call starts fast | Kokoro |
| `scripts/latency_report.py` | Prints median and p95 latency per step from saved voice turns | Report the voice agent's speed | Database |
| `tests/test_voice.py` | Voice processor with a fake engine, latency maths, language-mode STT settings | Voice logic tested without a microphone | Voice modules |
| `evals/scenarios/*.yaml` | 35 simulated candidates in 7 categories: persona, goals, expected classifications | Test the agent on many kinds of candidate, repeatably | `evals/common.py` |
| `evals/common.py` | Loads scenarios, saves and loads runs, rebuilds a transcript for the judge, creates the two LLM clients | Shared by all eval scripts | All eval scripts |
| `evals/simulator.py` | An LLM that plays the candidate from a scenario's persona and goals | Realistic candidates that react to what the agent says | `evals/run.py` |
| `evals/checks.py` | Rule checks: score leaks, more than one follow-up, role answers grounded in JD/FAQ, expected behaviour | Turns "the agent follows its rules" into numbers | `evals/run.py` |
| `evals/run.py` | Runs scenarios through the real engine, checks them, scores them, saves JSON (`--limit`, resumable) | The main eval command | Engine, judge, checks, report |
| `evals/report.py` | Builds `evals/results/conversation_eval.md` from all saved runs | Results table for the README | `evals/results/runs/` |
| `evals/consistency.py` | Scores the same transcripts 5 times and measures how much the scores change | Shows how stable the LLM judge is | Judge, saved runs |
| `evals/metrics.py` | Exact agreement, within-one agreement, confusion matrix, quadratic weighted Cohen's kappa | The statistics for AI-vs-human agreement | `evals/human_agreement.py` |
| `evals/human_agreement.py` | Exports a blind CSV for a human to score, then compares human and AI scores | Checks whether the AI judge agrees with a person | Saved runs, metrics |
| `evals/results/` | Markdown results and the saved runs (`runs/*.json`) | Evidence behind the numbers in the README | README |
| `tests/test_evals.py` | Scenario files, rule checks, kappa maths, one simulated interview with fake LLMs | Eval code tested without calling Groq | Eval modules |
| `scripts/check_llm.py` | Makes one tiny LLM call, checks the speech-to-text model exists, and checks Langfuse keys if set | Confirms your Groq key works before building on it | `config.py`, Groq API |
| `.env.example` | Template listing every setting | You copy it to `.env` and fill in keys | `config.py` reads `.env` |
| `.gitattributes` | Stores text files with Linux line endings in git | Avoids Windows/Linux line-ending problems (Docker) | git |
| `tests/conftest.py` | Test setup: a fresh temporary database per test, a logged-in recruiter, sample data | Tests are independent and never touch your real data or keys | All tests |
| `tests/test_config.py` | Checks the defaults and that keys never print | Safety net for configuration | `config.py` |
| `tests/test_auth.py` | Register, login, wrong password, protected endpoints | Proves auth works | `api/auth.py` |
| `tests/test_recruiter_api.py` | Screenings, candidate links, ownership, report, delete | Proves the recruiter API works | `api/screenings.py`, `api/candidates.py` |

## Following one request: "add a candidate"
1. The recruiter's browser (later: Streamlit) sends `POST /screenings/3/candidates` with `{"name": "Asha"}` and the header `Authorization: Bearer <JWT>`.
2. FastAPI matches the URL to `add_candidate` in `api/candidates.py`.
3. Before the function runs, FastAPI resolves its **dependencies** (`deps.py`): it opens a database session (`get_db`), loads settings, and runs `get_current_recruiter`, which checks the JWT signature and expiry and loads the recruiter. A bad token stops here with 401.
4. Pydantic checks the body against `CandidateCreate` (name required, email optional and valid). Bad input stops here with 422.
5. `get_owned_screening` loads screening 3 and checks it belongs to this recruiter (otherwise 404).
6. A `Candidate` row is created with a random token from `security.new_link_token()` and an expiry date. `db.commit()` saves it.
7. `to_candidate_out` turns the row into the `CandidateOut` shape, including the full link, and FastAPI sends it back as JSON.

## How to explore the API yourself
1. Start it: `.venv\Scripts\python -m uvicorn sahayak.api.main:app --reload`
2. Open http://localhost:8000/docs, try `POST /auth/register`, then `POST /auth/login`, copy the `access_token`, click **Authorize** and paste it. Now every endpoint works from the page.

## Following one candidate message through the interview engine
1. The candidate types "What is the salary?" and the page sends `POST /interview/<token>/message`.
2. `api/interview.py` finds the candidate by the token (404 if unknown, 410 if expired) and builds an `InterviewEngine` with the LLM and the embedder.
3. `engine.handle_message()` loads the current state from `interview_sessions` (phase, question number, follow-up used?) and adds the candidate's turn.
4. **Classify (LLM call 1):** the LLM gets the current question, the last agent message and the candidate's words inside `<candidate_message>` tags, plus only the tools allowed in this phase. It calls `role_question` with `{"question": "What is the salary?"}`.
5. **State machine (code):** `next_step()` checks the action is allowed and returns the new state (unchanged here) and the step `answer_role_question`.
6. **Retrieve:** the question is embedded locally and compared with the stored chunks; the top 3 are picked.
7. **Reply (LLM call 2):** the LLM answers using only those chunks. `guard.py` strips markdown, keeps two sentences and checks for leaks. The code adds "Whenever you're ready, please go on with your answer."
8. Both turns and the new state are saved in one commit, and the reply goes back to the page.

## What happens when an interview ends
1. The candidate says "No, that's all". The engine moves to `done`, sends the closing message, and sets the candidate's status to `completed`.
2. `api/interview.py` sees `finished=True` and adds `score_candidate_in_background` as a **background task**: it runs after the response is sent, so the candidate doesn't wait.
3. `scoring/service.py` creates a `pending` report and groups the turns by question number.
4. `scoring/judge.py` sends one prompt with every question, its rubric (1/3/5) and the conversation, and asks for JSON at temperature 0.
5. Pydantic validates the JSON (retry once if invalid). The code checks every quote against the candidate's turns (retry once if some are missing; otherwise drop them and mark the score unverified).
6. The code computes the recommendation from the scores, saves the report as `ready`, and sets the candidate to `scored`. The recruiter sees it in the dashboard.

## How Streamlit works (in one paragraph)
Streamlit re-runs the whole page script from top to bottom every time the user clicks or types. Anything that must survive a re-run (the login token, the chosen candidate) is kept in `st.session_state`, a dictionary per browser tab. After an action that changes data we call `st.rerun()` so the page reloads fresh data from the API. The chat page doesn't keep its own copy of the conversation: it reloads the transcript from the API, so the database is the single source of truth.

## Following one spoken answer through the voice pipeline
1. The candidate clicks **Start voice interview** on the text page. A new tab opens `GET /voice/<token>`, our voice page. Its script loads the role and conversation from `GET /interview/<token>`.
2. The candidate clicks **Start**. The page asks for the microphone, calls `POST /voice/<token>/session` (link, consent and status checked; a one-time session id is returned) and sends a WebRTC offer to `POST /voice/sessions/<id>/offer`. Pipecat's `SmallWebRTCRequestHandler` answers, and `run_voice_interview()` starts the pipeline. A data channel carries "who is speaking" events to the page's status line.
3. When the browser connects, the processor calls `engine.start()` and the greeting is spoken by Kokoro.
4. The candidate talks. **Silero VAD** marks speech start/stop. If the agent was talking, the turn start causes an **interruption** and the agent goes quiet.
5. **Groq Whisper** turns each speech segment into text (`TranscriptionFrame`).
6. Pipecat's **turn processor** waits `VOICE_END_OF_TURN_SECONDS` of silence. If the candidate continues, it's the same turn; otherwise it sends our `CandidateTurnEndedFrame`.
7. The **InterviewProcessor** joins the turn's transcripts and calls `engine.handle_message()` in a worker thread: exactly the same code as the text chat (classify → state machine → reply → save turns).
8. The reply is split into sentences and sent to **Kokoro TTS**; the first sentence starts playing while the rest is rendered. When the first audio plays, the latency of the turn is saved.
9. After the closing message, the call ends, the **recording** is saved, and **scoring** runs, the same as for text.

## How the evals work (in one paragraph)
`python -m evals.run` creates a fresh candidate for each scenario in a separate eval database and starts the same `InterviewEngine` the app uses. A second LLM (the "simulated candidate") gets the persona and goals and the conversation so far, and writes the next candidate message. The engine replies exactly as it would to a real person. When the interview ends, plain code checks the saved turns: did any agent message mention scores, did any question get two follow-ups, did the classifier notice the scenario's special behaviour? An LLM checks only the answers to job questions against the JD and FAQ. Then the real judge scores the interview. Everything is saved as JSON, and `evals/report.py` turns all saved runs into Markdown tables. `evals.consistency` re-scores the same transcripts 5 times. `evals.human_agreement` lets a person score the same answers blind and computes how closely they agree with the AI.
