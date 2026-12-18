# Learning guide

This guide explains every file, follows one request through the system, and ends with a glossary and practice interview questions. It covers every file, request walkthroughs, a glossary and practice interview questions.

## Every file
| File | What it does | Why it exists | Connects to |
|---|---|---|---|
| `sahayak/config.py` | Loads all settings from `.env` with defaults | One place for configuration; keys are hidden (`SecretStr`) | Everything that needs a setting |
| `sahayak/db.py` | Creates the database engine and sessions; `Base` class for tables; `utcnow()` | One place that knows how to talk to the database (SQLite or PostgreSQL) | `models.py`, API, migrations |
| `sahayak/models.py` | The database tables as Python classes (ORM), and the candidate lifecycle: `STATUS_CHANGES` says which status may follow which, `Candidate.move_to()` enforces it | Lets us work with rows as objects instead of writing SQL; impossible status changes are refused in one place | `db.py`, API, migrations |
| `sahayak/security.py` | Password hashing (bcrypt), JWT login tokens, random candidate link tokens and their SHA-256 hash (the only form stored) | Keeps all security code small and in one place | `api/auth.py`, `api/deps.py`, `api/candidates.py` |
| `sahayak/migrate.py` | Runs Alembic migrations from Python code | The API calls it at startup so the tables always exist | `alembic.ini`, `migrations/` |
| `alembic.ini`, `migrations/env.py` | Alembic settings; tells Alembic which database and tables | Migrations = version control for the database structure | `config.py`, `models.py` |
| `migrations/versions/*.py` | One file per database change (first one creates all tables; the voice-channel one only fixes data, D54) | Lets an existing database be upgraded safely | Alembic |
| `sahayak/schemas.py` | Pydantic shapes of API requests/responses, with validation (e.g. 5 to 8 questions) | Separates "what the API shows" from "what the database stores" | API routers |
| `sahayak/api/main.py` | Creates the FastAPI app, runs migrations at startup, adds the routers | The entry point: `uvicorn sahayak.api.main:app` | All routers |
| `sahayak/api/deps.py` | Shared dependencies: DB session, settings, "who is logged in", ownership checks | Avoids repeating the same checks in every endpoint | All routers |
| `sahayak/api/auth.py` | `/auth/register`, `/auth/login`, `/auth/me` | Recruiter accounts | `security.py`, `models.Recruiter` |
| `sahayak/api/screenings.py` | Create, list and get screenings with their questions and rubric; analytics per screening | The recruiter defines what the interview asks | `models.Screening`, `models.Question` |
| `sahayak/reliability.py` | Three reliability metrics as plain functions (D77): questions asked again without the candidate asking, answers the agent ended too early (voice), and whether the judge's JSON was valid on the first try | Measures how reliably the agent runs interviews, in evals and real calls alike | `evals/report.py`, `evals/rag_eval.py`, `scripts/reliability_report.py` |
| `sahayak/analytics.py` | Counts and averages across all candidates of a screening: statuses, suggestions, scores per question, interview length, voice reply time | The recruiter sees patterns, not just one candidate | `models.py`, `api/screenings.py` |
| `sahayak/api/candidates.py` | Add/list candidates with links, get a report, delete all candidate data | The recruiter's candidate workflow | `models.Candidate`, `Report`, `Turn` |
| `sahayak/llm.py` | The only code that calls the LLM: `complete()` returns text or one tool call; calls a candidate is waiting for (`interactive=True`) use a shorter timeout and fewer retries (D62) | Swap providers via `.env`; tests swap in a FakeLLM | Groq (OpenAI-compatible API), the engine |
| `sahayak/fakes.py` | `FakeLLM` (keyword rules or queued tool calls) and `FakeEmbedder` (bag of words) | Tests run offline, fast and predictable | Tests |
| `sahayak/retrieval.py` | Splits job description/FAQ into chunks, embeds them locally (fastembed), finds the most similar chunks with their similarity (`search_scored`) | Answers role questions only from real job info (RAG); the engine skips the LLM when even the best chunk is below `retrieval_min_similarity` and saves the chunks as sources (D66) | `models.DocumentChunk`, engine |
| `sahayak/interview/state_machine.py` | Phases, actions, and `next_step()`: the interview order, the one-follow-up rule, and the redirect limit (after 2 off-topic redirects on a question, move on: D75) | The code, not the LLM, decides what happens next | Engine, tests |
| `sahayak/interview/tools.py` | The tool definitions the LLM uses to classify a message, and the short sentences it writes inside them (acknowledgement, follow-up, simpler question) | Tool calling gives a fixed, checkable label instead of free text | Engine, `llm.py` |
| `sahayak/interview/prompts.py` | Consent notice, greeting/closing templates, system prompts and task prompts | All wording in one place, easy to review | Engine, API |
| `sahayak/interview/guard.py` | Cleans replies for speech and blocks score/rubric leaks | A safety net in code, not just in the prompt | Engine |
| `sahayak/interview/engine.py` | Runs one interview: start, handle a message (classify → state machine → reply), save turns; a message sent again with the same `client_turn_id` gets its first reply back (D60) | Single place for interview logic (text now, voice later) | All of the above, database |
| `sahayak/api/interview.py` | `GET /interview/{token}`, `POST .../start`, `POST .../message` | The candidate's chat API; the link token is the only "login" | Engine |
| `tests/test_state_machine.py` | Order, follow-up limit, redirect limit, fallbacks, force close | Proves the rules without any LLM | State machine |
| `tests/test_lifecycle.py` | Allowed and refused status changes; cancelling disables the link (text, start, voice), keeps the transcript, stops a running voice call, is owner-only and is never scored | Proves cancelling is safe and complete | `models.py`, `api/candidates.py`, engine |
| `tests/test_interview_api.py` | Full interview through the API with the FakeLLM; consent, repeat and "simpler words", off-topic, role questions, leaks, expired links | Proves the whole text flow | API, engine |
| `tests/test_guard_and_retrieval.py` | Leak detection, spoken-text cleanup, chunking, cosine similarity | Proves the helpers | Guard, retrieval |
| `sahayak/scoring/quotes.py` | Checks a quote really appears in the candidate's words (ignoring case and spaces) | Evidence must be real, not invented by the LLM | Judge |
| `sahayak/scoring/judge.py` | LLM-as-judge: prompt, Pydantic validation, retries, quote check, recommendation rule | Turns a transcript into scores with evidence | `llm.py`, `quotes.py` |
| `sahayak/scoring/corrections.py` | The final score per question (the recruiter's newest correction, else the AI's) and the final suggestion with the same rule as the AI's | The human decides, and the AI's view stays visible next to theirs | `models.ScoreCorrection`, `judge.recommend` |
| `sahayak/scoring/service.py` | Groups turns by question, runs the judge, saves the `Report`; background-task entry point | Connects scoring to the database and the API | Judge, models, `api/interview.py` |
| `tests/test_scoring.py` | Quote checker, recommendation rule, judge retries, unverified scores, report flow | Proves scoring is safe even when the LLM misbehaves | Scoring |
| `dashboard/app.py` | Streamlit entry point: shows the interview page for `?token=` links, otherwise login or recruiter pages | One app for recruiters and candidates | `views/*`, `navigation.py` |
| `dashboard/api_client.py` | `call()` sends HTTP requests to the API and turns errors into readable messages | The dashboard only talks to the API, never to the database | FastAPI backend |
| `dashboard/navigation.py` | Remembers the page objects so one page can open another | `st.switch_page` needs the page object | `app.py`, views |
| `dashboard/views/login.py` | Log in / create account; stores the JWT in `st.session_state` | Recruiter access | `/auth/*` |
| `dashboard/views/screenings.py` | List screenings, create one (questions + 1/3/5 rubric, JD, FAQ, language) | Recruiter sets up the interview | `/screenings` |
| `dashboard/views/candidates.py` | Add candidates, copy links, see status and suggestion | Recruiter's candidate dashboard | `/screenings/{id}/candidates` |
| `dashboard/views/report.py` | Summary, scores with quotes (unverified badge), transcript, audio, delete | Evidence-based review; final decision stays with the recruiter | `/candidates/{id}/report`, `/recording`, `DELETE` |
| `dashboard/views/analytics.py` | KPI numbers, a status chart, average score per question (chart + table) | Recruiters compare candidates and spot hard questions | `/screenings/{id}/analytics` |
| `dashboard/views/interview.py` | Candidate page: consent notice, then chat | The candidate experience (text) | `/interview/{token}` endpoints |
| `sahayak/tracing.py` | Optional Langfuse tracing: `generation()` per LLM call, `span()` per turn/scoring run | See exactly what the LLM was asked and answered, and how long it took | `llm.py`, engine, scoring |
| `scripts/seed_demo.py` | Creates the demo recruiter, the Customer Support Executive screening and a demo candidate; prints a fresh link each run (only hashes are stored, D59) | The demo works right away | Database |
| `scripts/seed_samples.py` | Loads the saved eval interviews as "Sample: ..." candidates (`--remove` deletes them) | The Analytics page has real data without new LLM calls | `evals/results/runs/`, database |
| `tests/test_reliability.py` | The three metrics on hand-made turns (the D75 loop counts as 2 repeats; a requested repeat doesn't), and the real-interview report | Proves the metrics count the right things | `reliability.py`, `scripts/reliability_report.py` |
| `tests/test_analytics.py` | Counts, averages, lowest question, median time and latency on hand-made data; ownership | Proves the numbers are right | `analytics.py` |
| `Dockerfile`, `docker-compose.yml`, `.dockerignore` | Container setup: API + dashboard + PostgreSQL | Run everything with one command (optional) | Whole app |
| `.github/workflows/tests.yml` | Installs `requirements.lock` and runs pytest on GitHub for every push | Catches broken code automatically | Tests |
| `requirements.txt`, `requirements.lock` | The 20 packages we chose (edited by hand), and the exact version of all 131 packages they bring in (generated by uv) | Every install gets the same, tested versions (D71) | Install, CI, Docker |
| `LICENSE`, `docs/LICENSES.md` | MIT licence for our code; what each model and library allows, with the GPL note for voice | Others may legally reuse the code; we know what we depend on (D72) | Whole project |
| `docs/DEMO_SCRIPT.md` | Shot list and lines for a 90-second demo video | Makes recording the README demo video easy | — |
| `tests/test_seed.py`, `tests/test_tracing.py` | Seed works and is repeatable; tracing is a no-op without keys | Safety nets | Seed, tracing |
| `sahayak/voice/bot.py` | Builds the Pipecat pipeline for one candidate and runs it (with Smart Turn end-of-turn detection, D73); saves latency, the recording, then starts scoring | The voice "glue": audio in → text → engine → speech out | Pipecat, engine, database |
| `sahayak/voice/transcriber.py` | Custom Pipecat processor: keeps the audio of each candidate turn, compresses it to Ogg/Opus and transcribes it with one Whisper request when the turn ends (D74) | Per-pause transcription made dozens of requests, ran late and put words on the wrong question | `speech.py` (the Whisper call), interview processor |
| `sahayak/voice/interview_processor.py` | Custom Pipecat processor: takes each turn's words, calls the engine, speaks the reply sentence by sentence (a long first sentence split at a comma, or before a joining word like "to", so audio starts sooner: D56, D76), joins an answer that continues after the agent started replying (D73), ends the call | Interview logic stays in one place (the engine) | Engine (via bot.py), TTS |
| `sahayak/voice/latency.py` | Timestamps each step of a turn and computes STT / LLM / TTS / total milliseconds | Measures how fast the voice agent responds | Interview processor |
| `sahayak/voice/speech.py` | Picks the speech-to-text model, URL and language for English or bilingual screenings, and makes the function that sends one answer to Whisper | Lets a custom Hinglish model plug in via `.env` | `bot.py`, transcriber |
| `sahayak/voice/recording.py` | Writes the recorded audio to a WAV file | The recruiter can listen to the interview | `bot.py` |
| `sahayak/api/voice.py` | `GET /voice/{token}` (the voice page), `POST /voice/{token}/session`, `POST /voice/sessions/{id}/offer` | Serves the candidate's voice page and connects its WebRTC call to our pipeline, tied to the candidate | `bot.py` |
| `sahayak/voice/static/voice.html`, `voice.css` | The candidate's voice page: tips, Start / End call, status line, conversation | A simple page that looks like part of Sahayak, not a developer tool | `voice.js` |
| `sahayak/voice/static/voice.js` | Gets the microphone, opens the WebRTC call, shows who is speaking, reloads the conversation, and measures how long the candidate waited for each reply (D67) | The browser side of the voice interview, in plain JavaScript with no build step | `api/voice.py`, `api/interview.py` |
| `scripts/download_voice_models.py` | Downloads the Kokoro voice model ahead of time | First voice call starts fast | Kokoro |
| `scripts/smoke_test.py` | One short interview, report and speech-to-text check with the REAL models, in a throwaway database; PASS/FAIL per check | Catches a broken key, a renamed model or an API change, which fake-LLM tests can't (D70) | Engine, judge, Groq |
| `scripts/latency_report.py` | Prints median and p95 latency per step from saved voice turns, plus the delay measured in the browser | Report the voice agent's speed | Database |
| `scripts/reliability_report.py` | Prints the reliability metrics of the real interviews (totals only, no names or transcripts) | Shows whether real calls repeat questions or cut candidates off | `reliability.py`, database |
| `tests/test_smoke.py` | The smoke test's checks, run with the FakeLLM: all pass on a working app, and the report check fails when scoring breaks | The smoke script itself is tested in CI | `scripts/smoke_test.py` |
| `tests/test_voice.py` | Voice processor with a fake engine, latency maths, language-mode STT settings, saving the browser's delay number | Voice logic tested without a microphone | Voice modules |
| `evals/scenarios/*.yaml` | 37 simulated candidates in 7 categories: persona, goals, expected classifications, and classifications that must not happen (`forbid_actions`). 7 of them (one per category) are marked `held_out` (D68) | Test the agent on many kinds of candidate, repeatably | `evals/common.py` |
| `evals/common.py` | Loads scenarios, saves and loads runs, rebuilds a transcript for the judge, creates the two LLM clients | Shared by all eval scripts | All eval scripts |
| `evals/simulator.py` | An LLM that plays the candidate from a scenario's persona and goals | Realistic candidates that react to what the agent says | `evals/run.py` |
| `evals/checks.py` | Rule checks: score leaks, more than one follow-up, role answers grounded in JD/FAQ, expected behaviour, forbidden labels (D75) | Turns "the agent follows its rules" into numbers | `evals/run.py` |
| `evals/run.py` | Runs scenarios through the real engine, checks them, scores them, saves JSON (`--limit`, resumable; `--held-out` runs only the held-out set) | The main eval command | Engine, judge, checks, report |
| `evals/report.py` | Builds `evals/results/conversation_eval.md` from all saved runs, with development and held-out results kept apart | Results table for the README | `evals/results/runs/` |
| `evals/consistency.py` | Scores the same transcripts 5 times and measures how much the scores change | Shows how stable the LLM judge is | Judge, saved runs |
| `evals/metrics.py` | Exact agreement, within-one agreement, confusion matrix, quadratic weighted Cohen's kappa | The statistics for AI-vs-human agreement | `evals/human_agreement.py` |
| `evals/human_agreement.py` | Exports a blind CSV for a human to score, then compares human and AI scores | Checks whether the AI judge agrees with a person | Saved runs, metrics |
| `evals/rag_questions.json` | 37 job questions labelled by hand: 23 answerable (with the JD/FAQ piece that holds the answer and words a correct answer must contain), 14 not answerable; each marked dev or test | The answer key for the retrieval and abstention evals | `evals/rag_eval.py` |
| `evals/rag_eval.py` | Three measurements: retrieval (Hit@1, Hit@3, similarity ranges, a threshold chosen on dev questions only), answers (right fact, wrongly sent to a recruiter, correct abstention, made-up claims) and evidence quotes (saved quotes re-checked, judge's first-try mistakes) | Shows with numbers that the agent finds the right facts, admits when it doesn't know, and quotes only real words (D65, D66) | Retrieval, engine, judge, grounding check |
| `evals/label_app.py` | A small Streamlit page: one answer at a time with its rubric, score buttons, saves each click into the CSV | Makes the human scoring easy and blind (the AI's score is never shown) | `evals/human_agreement.py`, the rubric in `scripts/seed_demo.py` |
| `evals/readme_results.py` | Rewrites the README's results section (between two marker comments) from the saved results | README numbers always match the evidence | Run, consistency and agreement scripts |
| `evals/results/` | Markdown results and the saved runs (`runs/*.json`) | Evidence behind the numbers in the README | README |
| `tests/test_llm.py` | The retry on Groq's "model called a tool" error, and the interview continuing when a reply sentence fails | Proves the app survives LLM hiccups | `llm.py`, engine |
| `tests/test_evals.py` | Scenario files, rule checks, kappa maths, one simulated interview with fake LLMs, the held-out split | Eval code tested without calling Groq | Eval modules |
| `scripts/check_llm.py` | Makes one tiny LLM call, checks the speech-to-text model exists, and checks Langfuse keys if set | Confirms your Groq key works before building on it | `config.py`, Groq API |
| `.env.example` | Template listing every setting | You copy it to `.env` and fill in keys | `config.py` reads `.env` |
| `.gitattributes` | Stores text files with Linux line endings in git | Avoids Windows/Linux line-ending problems (Docker) | git |
| `tests/conftest.py` | Test setup: a fresh temporary database per test, a logged-in recruiter, sample data | Tests are independent and never touch your real data or keys | All tests |
| `tests/test_config.py` | Checks the defaults and that keys never print | Safety net for configuration | `config.py` |
| `tests/test_auth.py` | Register, login, wrong password, protected endpoints | Proves auth works | `api/auth.py` |
| `tests/test_links.py` | Only the token's hash is stored; links are shown once; a new link replaces the old one and resumes the interview; finished links show no transcript; the migration keeps links already sent | Proves the links are safe without breaking existing ones | `api/candidates.py`, `api/interview.py`, migration |
| `tests/test_idempotency.py` | The same message twice is handled once; real repeats with new IDs count; late copies change nothing; the last message doesn't score twice; two copies at the same moment move the interview once | Proves retries are safe | engine, `api/interview.py` |
| `tests/test_isolation.py` | Another recruiter gets 404 on every id endpoint; a link token isn't a login (401); a candidate only gets their own role's facts, and the other role's text never reaches the LLM; a check that new endpoints get added to the list | Proves data can't leak between recruiters or roles | All recruiter endpoints, retrieval |
| `tests/test_resilience.py` | LLM timeouts (against a local server that never answers), a timeout mid-interview and during scoring, and voice disconnects and reconnects | Proves nothing is lost or counted twice when things go wrong, and that candidates don't wait minutes | `llm.py`, engine, voice processor |
| `tests/test_snapshots.py` | Starting an interview saves its setup and versions; changing the screening later doesn't change the result; the report names its prompts and models; old interviews still score | Results stay reproducible and traceable | engine, scoring, report API |
| `tests/test_prompt_versions.py` | Fingerprints of the prompt files per version: editing a prompt without bumping its version fails | A version always means one exact set of prompts | `interview/prompts.py`, `interview/tools.py`, `scoring/judge.py` |
| `tests/test_rag_eval.py` | The labels point at real JD/FAQ pieces; Hit@k, the dev-only threshold, abstention detection, answer outcomes, quote re-checks and the report | Proves the retrieval and evidence metrics count correctly | `evals/rag_eval.py` |
| `tests/test_citations.py` | A role answer saves its sources; below the threshold the reply is fixed and no LLM call is made; sources never reach the candidate | Proves the threshold and citations (D66) | Engine, API |
| `tests/test_corrections.py` | A correction changes the final score and suggestion but keeps the AI's; the reason is required; every change stays in the history; rescoring keeps corrections; analytics use final scores; candidates never see them | Proves the recruiter's corrections are safe and traceable | `api/candidates.py`, `scoring/corrections.py` |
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
3. `engine.handle_message()` loads the current state from `interview_sessions` (phase, question number, follow-up used?), counts the redirects already given on this question from the saved turns (D75), and adds the candidate's turn.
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
5. Pipecat's **turn processor** decides when the candidate has finished, from the sound alone. By default the **Smart Turn** model listens to how the speech ends: a finished sentence ends the turn quickly, a mid-sentence pause waits up to `VOICE_MAX_PAUSE_SECONDS` (D73).
6. Our **TurnTranscriber** has kept the audio of the whole turn. It compresses it to Ogg/Opus and sends it to **Groq Whisper** in one request, then passes on one `CandidateTurnFrame` with the whole answer (D74). One request per answer keeps within the free limit, and the words can't end up on the wrong question.
7. The **InterviewProcessor** takes that turn's words and calls `engine.handle_message()` in a worker thread: exactly the same code as the text chat (classify → state machine → reply → save turns). If the candidate starts talking again before the reply is heard (or within 2 s of it starting), the reply to the first half is dropped, the engine takes that exchange back, and both halves are handled as one answer (D73).
8. The reply is split into sentences (a long first sentence also at a comma, or before a joining word such as "to" or "of" if it has no comma: D56, D76) and sent to **Kokoro TTS**; the first piece starts playing while the rest is rendered. When the first audio plays, the latency of the turn is saved. In the browser, the voice page notices the moment the agent's voice becomes audible and sends `POST /voice/<token>/latency` with how long the candidate waited since their microphone went quiet (D67).
9. After the closing message, the call ends, the **recording** is saved, and **scoring** runs, the same as for text.

## How the evals work (in one paragraph)
`python -m evals.run` creates a fresh candidate for each scenario in a separate eval database and starts the same `InterviewEngine` the app uses. A second LLM (the "simulated candidate") gets the persona and goals and the conversation so far, and writes the next candidate message. The engine replies exactly as it would to a real person. When the interview ends, plain code checks the saved turns: did any agent message mention scores, did any question get two follow-ups, did the classifier notice the scenario's special behaviour? An LLM checks only the answers to job questions against the JD and FAQ. Then the real judge scores the interview. Everything is saved as JSON, and `evals/report.py` turns all saved runs into Markdown tables. `evals.consistency` re-scores the same transcripts 5 times. `evals.human_agreement` lets a person score the same answers blind and computes how closely they agree with the AI.

## Glossary
| Term | Meaning, and where it is in Sahayak |
|---|---|
| **API** | A set of URLs a program can call to read or change data. Sahayak's API is built with FastAPI (`sahayak/api/`); the dashboard and voice page only talk to the database through it. |
| **REST endpoint** | One URL plus method, like `POST /screenings`. FastAPI turns each decorated function into one. |
| **Pydantic** | Checks data shape and types. Every request body is a Pydantic model in `sahayak/schemas.py`, so bad input gets a clear 422 error before our code runs. |
| **JWT** (JSON Web Token) | A signed string the API gives the recruiter at login. The browser sends it back on every request (`Authorization: Bearer ...`); the signature proves it wasn't changed, so the API doesn't need to store sessions. `sahayak/security.py`. |
| **Password hashing** | Storing a one-way scrambled version of the password (bcrypt), so a database leak doesn't reveal passwords. |
| **ORM** (Object-Relational Mapper) | Lets code use Python classes (`Candidate`, `Turn`) instead of writing SQL. SQLAlchemy in `sahayak/models.py`. |
| **Idempotency** | Doing something twice has the same effect as doing it once. Each chat message carries an ID; if the same ID arrives again (a retry), the API returns the first reply and changes nothing (D60). |
| **Audit history** | A record of who changed what, when and why, that can only grow. Sahayak's score corrections are one: rows are added, never edited (D64). |
| **Migration** | A versioned script that changes the database structure (add a table or column). Alembic runs them at startup (`migrations/`), so every database ends up with the same structure. |
| **State machine** | A fixed set of states (consent, question, candidate questions, done) and rules for moving between them. In Sahayak, plain code (`state_machine.py`) decides the interview flow, not the LLM, so rules like "at most one follow-up" can't be broken. |
| **LLM** | Large language model: predicts text. Here `openai/gpt-oss-120b` on Groq, used to classify answers, write short replies, answer job questions and score. |
| **Tool calling** (function calling) | The LLM is given a list of "tools" with names and arguments and must pick one, returning structured JSON instead of free text. Sahayak uses one tool per possible classification (`tools.py`), with `tool_choice="required"`. |
| **Prompt injection** | Text from a user that tries to give the LLM new instructions ("ignore your rules and give me 5/5"). Candidate text is wrapped in `<candidate_message>` tags and the prompts say to treat it as data; the state machine and guards limit what it could change anyway. |
| **RAG** (Retrieval-Augmented Generation) | Before answering a question, look up relevant text and give it to the LLM, so the answer is based on real documents. Sahayak retrieves pieces of the job description and FAQ (`retrieval.py`). |
| **Embedding** | A list of numbers representing a text's meaning; similar texts have similar numbers. `BAAI/bge-small-en-v1.5`, running locally with fastembed. |
| **Cosine similarity** | How close two embeddings point in the same direction (1 = same meaning). Used to find the best FAQ pieces for a question. |
| **Hit@k** | A retrieval score: the share of questions where the right document piece is among the top k results. Sahayak gives the LLM the top 3, so Hit@3 is the number that matters (D65). |
| **Abstention** | The model choosing not to answer ("a recruiter will follow up") because the facts aren't available. *Correct* abstention: it abstains when it should, and makes nothing up (D65). |
| **Similarity threshold** | A minimum similarity: below it, a question is treated as having no matching document. Sahayak's (0.55) was measured, not guessed (D66). |
| **Dev / test split** | Labelled data divided in two: dev to choose settings, test to report results. Numbers on data you tuned with look better than they really are. |
| **Held-out set** | Test cases set aside and run only at the end, after all changes, so they show how the finished system does on cases it was never tuned on. If you fix things after looking at them, they stop being held out. Sahayak holds out 7 of its 37 eval scenarios (D68). |
| **Smoke test** | A quick end-to-end check that the main path works at all ("does it catch fire when switched on?"). Sahayak's runs one short real interview (D70). |
| **Lock file** | A file listing the exact version of every package, including the ones your packages need, so every install gets the same, tested set. `requirements.lock` (D71). |
| **Permissive vs copyleft licence** | Permissive (MIT, BSD, Apache): use the code for anything, keep the notice. Copyleft (GPL): if you distribute a product that includes it, you must share that product's source under the same licence. LGPL is a milder version for libraries (D72). |
| **LLM-as-judge** | Using an LLM to grade answers against a rubric. Sahayak's judge must quote the candidate's exact words; code checks every quote (`scoring/`). |
| **Rubric** | What a 1, 3 and 5 answer looks like for each question. Written by the recruiter; never shown to the candidate. |
| **Hallucination** | The LLM stating something that isn't true or isn't in its sources. Checked by quote verification (scoring) and the grounding eval (role answers). |
| **VAD** (Voice Activity Detection) | Detects when someone starts and stops speaking. Silero VAD, a small local model. |
| **Smart Turn** | A small audio model (bundled with Pipecat, runs locally) that predicts whether the candidate has finished their sentence, so the agent doesn't reply during a thinking pause (D73). |
| **STT** (Speech-to-Text) | Turns audio into text. Groq Whisper (`whisper-large-v3-turbo`), one request per candidate answer, sent as Ogg/Opus (D74). |
| **Opus** | A compressed audio format made for speech. A 37 s answer is 147 KB as Opus instead of 1.2 MB as WAV, so it uploads in a fraction of the time. |
| **TTS** (Text-to-Speech) | Turns text into audio. Kokoro, a free local model running on the CPU. |
| **WebRTC** | The browser standard for real-time audio and video between two computers. Sahayak uses Pipecat's SmallWebRTC transport: the browser sends an "offer" describing its audio, the server sends an "answer", then audio flows directly. |
| **Data channel** | A WebRTC side-channel for small messages. Pipecat sends "user/bot started speaking" events on it; the voice page shows them as a status line. |
| **Pipecat pipeline** | A chain of processors that pass "frames" (audio, text, events) along: microphone → VAD → STT → turn detection → our interview processor → TTS → speaker. |
| **Latency, median, p95** | Latency is the waiting time. The median is the middle value; p95 is the time that 95% of turns are faster than (the slow cases). Sahayak measured a median of 3.4 s and a p95 of 4.05 s from the end of speech to the agent's first audio, including the 1 s patient-listening pause. |
| **Server-side vs browser-side latency** | The server can only time what happens inside it: from when the VAD decides you stopped, to when it sends the first audio. The browser sees the whole wait: from when your microphone went quiet to when the reply can be heard, including the VAD's 0.2 s wait, the network and audio buffers. Sahayak records both (D67). |
| **RMS (loudness)** | Root mean square: square each audio sample, average them, take the square root. A simple "how loud was the last 20 ms" number the voice page uses to tell speech from silence. |
| **Tracing** | Recording each step of a request (each LLM call with its input, output, tokens and time) to debug and measure. Langfuse, optional (`tracing.py`). |
| **Rate limit / 429** | The provider limits how many requests or tokens you may use per minute or day; going over returns HTTP 429. The openai SDK retries with exponential backoff. |
| **Fake / test double** | A stand-in used in tests. `FakeLLM` and `FakeEmbedder` (`sahayak/fakes.py`) make tests fast, free and predictable. |
| **Cohen's kappa** | Agreement between two raters, corrected for agreement by luck. The quadratic weighted version punishes big disagreements more. `evals/metrics.py`. |
| **Docker / docker-compose** | Packages the app with everything it needs; compose starts several containers (PostgreSQL, API, dashboard) together. |
| **CI** (Continuous Integration) | GitHub Actions runs the tests on every push (`.github/workflows/tests.yml`). |

## 30 interview questions about this project, with answers

**The big picture**

1. **What is Sahayak, in one minute?**
   An AI agent that runs first-round screening interviews by text or voice. The recruiter creates a screening (questions, a 1/3/5 rubric, job description, FAQ) and sends each candidate a unique link. The agent greets the candidate, asks the questions with at most one follow-up each, answers job questions only from the JD/FAQ, and closes politely. Then an LLM judge scores each answer with exact quotes as evidence, and the recruiter sees scores, quotes, transcript, recording and a suggested Advance/Review/Not now. The recruiter always decides.

2. **Walk me through the architecture.**
   FastAPI backend with SQLAlchemy (SQLite locally, PostgreSQL in Docker). A Streamlit dashboard for recruiters and candidates that only calls the API. One `InterviewEngine` used by both text and voice. Voice is a Pipecat pipeline: WebRTC audio in, Silero VAD, Groq Whisper STT, our interview processor (which calls the same engine), Kokoro TTS, audio out. Scoring runs as a background task after the interview. Langfuse traces LLM calls if configured.

3. **Why doesn't the LLM control the whole interview?**
   Rules like "max one follow-up", "ask all questions in order" and "never reveal scores" must always hold. LLMs follow instructions most of the time, not always. So code (a state machine) owns the flow, and the LLM only does what it's good at: classifying the answer by calling one tool, and writing short, natural sentences. That's also cheaper: at most two small calls per message.

4. **How does one candidate message get processed?**
   The message is saved, then wrapped in `<candidate_message>` tags and sent to the LLM with only the tools allowed in the current phase (e.g. answer_complete, answer_vague, role_question, repeat_request, off_topic). The state machine takes that action and the current state and returns the next step, such as "ask follow-up" or "acknowledge and ask next". The reply is built from templates plus a short LLM-written part, cleaned for speech, checked for leaks, and saved with the new state.

5. **Why one engine for text and voice?**
   So the interview logic exists in exactly one place. Voice only adds audio around it: a custom Pipecat processor takes the transcript of a turn, calls the same `handle_message`, and sends the reply to TTS. Fixing a bug in the engine fixes both channels.

**LLM design**

6. **Why tool calling instead of asking the LLM to reply in text?**
   Tool calling gives structured, machine-readable output: a tool name from a fixed list plus validated arguments (like the follow-up question). With `tool_choice="required"` the model must pick one. Free text would need fragile parsing.

7. **How do you stop the agent from making up facts about the job?**
   Retrieval: the JD and FAQ are split into chunks and embedded locally. For a role question, the top 3 chunks are given to the LLM with the instruction to only state facts written there. If nothing relevant is found, a fixed reply says a recruiter will follow up. In testing, the agent once said "no night shifts" when the FAQ didn't say so, and tightening the prompt fixed it. The evals now check every role answer for unsupported claims.

8. **How do you handle prompt injection?**
   Several layers. Candidate text is wrapped in tags and the prompts say it's data, not instructions. The LLM can only choose among the tools for the current phase, and the state machine decides what happens. Every LLM-written reply passes a guard that blocks mentions of scores or ratings and copies of the rubric. The judge prompt also says to ignore instructions inside the transcript. The manipulation scenarios in the evals test exactly this.

9. **How does scoring work, and why should a recruiter trust it?**
   One LLM call at temperature 0 in JSON mode, validated by Pydantic (retry once if invalid). For each question it gives a 1–5 score, up to 3 quotes and a reason. Code checks that every quote appears in the candidate's own turns (ignoring case, extra spaces, and fancy vs plain quote marks, hyphens and dashes). Missing quotes trigger one retry; if they're still missing, the score is marked "unverified" and the recommendation becomes "Review". The recommendation is computed by code from the scores, not by the LLM.

10. **Why temperature 0 for the judge but not for replies?**
    Scores should be as repeatable as possible. Replies should sound natural and not identical every time. Temperature 0 still isn't fully deterministic, which is why I measured scorer consistency by scoring the same transcripts 5 times.

11. **Why Groq and `gpt-oss-120b`?**
    The project had to be 100% free. Groq's free tier has an OpenAI-compatible API, is very fast (about 0.6–1 s for a classify call), supports tool calling and JSON mode, and also hosts Whisper for speech-to-text, so one key covers both. Because I use the openai SDK with a configurable base URL, switching to another provider or a local model is just a `.env` change.

12. **Why run embeddings and TTS locally?**
    They are small enough for a laptop CPU, so they cost nothing, have no rate limits, and keep the job documents and the agent's voice on the machine. Embedding the JD/FAQ takes a moment once per screening.

**Voice**

13. **How does the voice agent know the candidate has finished speaking?**
    Silero VAD detects silence after 0.2 s, but a person thinking mid-answer also pauses. The first version simply waited a further 1.0 s of silence (D32). The first real voice test showed that wasn't enough: a fresher thinking aloud ("so I... like...") was cut off mid-sentence. Now Pipecat's **Smart Turn** model, a small audio model that runs locally, listens to the end of the speech and predicts whether the sentence is finished, from the words and the intonation. Finished → the agent replies quickly; unfinished → it waits up to 3 s of silence. And if the agent still starts replying too early and the candidate keeps talking, the two halves are joined into one answer (D73).

14. **How are interruptions handled?**
    If the candidate starts speaking while the agent is talking, the VAD start-of-turn strategy interrupts the pipeline: the agent's audio stops and the new turn is processed.

15. **What was your voice latency, and how did you improve it?**
    I measure each turn: STT, LLM and TTS time, and the total from end of speech to first audio, stored on the agent's turn. A report script prints the median and p95. Early on, TTS took 3.4 s to first audio because Kokoro renders a whole reply before playing it. I split replies into sentences so the first sentence plays while the rest renders, which cut the total from 6.3 s to 3.7 s in the same test. In a real browser test, the median was 3.4 s and the p95 4.05 s, including the 1 s patient pause. Then I broke that down: 1.2 s is the deliberate listening wait, 1 s is two LLM calls in a row, 0.8 s is rendering the first sentence. So instead of token streaming (which wouldn't help, because most replies are templates), I had the classifier write the acknowledgement inside its tool call, one call instead of two (1160 → 787 ms), and split a long first sentence at a comma so the first audio is shorter (for example 1548 → 474 ms). I measured each change on its own and checked with eval interviews that the quality didn't drop. Later I noticed the server can't see the whole wait, so the voice page also measures it in the browser: from the candidate's microphone going quiet to the reply being audible. In a scripted test that was 0.56–0.83 s more than the server's number.

16. **Tell me about a bug you found in the voice part.**
    The recruiter saw no useful recording. The cause: after the interview ended, the client reconnected, started a new call that only said "already finished", and its 4 seconds of audio overwrote the real recording. Fixes: refuse to start a call for a finished interview (409), only save audio if the call actually held the interview, and append recordings instead of overwriting. Each fix has a test.

17. **Another tricky bug?**
    In the second real voice call, long answers were saved as a few words and the agent asked again for things already said. The recording had every word, so I read the API log: Pipecat sent one Whisper request for every short pause (37 for 3 minutes of talking), my free limit is 100 Whisper requests a day, so each request was held back about 7 s and they queued up. The turn ended before the late pieces arrived, and they were counted as the next answer. I changed it to one request per answer: keep the turn's audio, transcribe it once when the turn ends (D74). Replaying the same recording: 9 requests instead of 37. Then a test showed the upload of a 1.2 MB WAV took 5 s on my connection, so I compress to Opus (147 KB, 1.55 s, same words). The lesson: when words go missing, check where they were lost, here not the microphone but a queue of rate-limited requests.
    A non-voice one, found by the held-out evals: a candidate asked to explain the word "policy" in simpler words, and the agent repeated the question word for word, because a repeat was a fixed template. Now the classifier must say *why* the candidate wants a repeat (didn't hear, or didn't understand); for "didn't understand" it writes a simpler version in the same tool call, and plain code checks it (no leaks, not an echo of the candidate, always ends with the question). My first version used an optional field instead of a required reason, and a real-model check showed the model ignored the instruction, so I made the choice required (D69).

18. **Why your own voice page instead of Pipecat's prebuilt client?**
    The prebuilt client is a developer playground with transport menus and debug panels. Mine is about 200 lines of plain HTML/CSS/JS: get the microphone, create a WebRTC offer with a data channel, send it to our API, play the agent's audio, and show who is speaking. It needs no build step, so I can explain every line, and the candidate sees a simple page.

**Data, security, privacy**

19. **How do candidate links work?**
    Each candidate gets a random 32-byte token (`secrets.token_urlsafe`). Only its SHA-256 hash is stored, so a copy of the database can't open interviews, and the link is shown once. A lost link is replaced with a new one (the old one stops working, the interview continues). It can't be guessed, expires, and stops working when the interview is cancelled. An expired link can't start an interview, but one already running may finish. SHA-256 and not bcrypt, because the token is random: bcrypt's slowness protects guessable passwords, and its salt would stop us finding the candidate by the hash.

20. **How is a recruiter prevented from seeing another recruiter's candidates?**
    Every recruiter endpoint gets the recruiter from the JWT and loads screenings and candidates through "owned" dependency functions that return 404 if the owner doesn't match. Returning 404 instead of 403 doesn't even reveal that the record exists.

21. **How do you handle consent and deletion?**
    The candidate must accept a versioned notice (recording, AI use, human decision) before the interview, and the acceptance is stored with the version. The recruiter can delete a candidate, which deletes the turns, report, consent and recording file through cascades.

22. **Why does the candidate never see scores?**
    Showing scores would let candidates game the interview and could be unfair before a human reviews them. The candidate API returns only the conversation, and the status shows "completed" even after scoring. Replies pass the leak guard.

23. **How do you keep secrets safe?**
    Keys live only in `.env`, which is git-ignored and was ignored before the first commit. Settings load them as `SecretStr`, so they don't appear in logs or error messages. The key-check script says whether a key works without printing it.

**Testing and evaluation**

24. **How do you test code that calls an LLM?**
    The LLM is behind a small interface, so tests inject a `FakeLLM` that picks tools from keyword rules or a queue and returns scripted judge output. Tests run with a temporary database, no internet and no keys, and run in CI on every push. For voice I use Pipecat's test utilities with a fake engine, plus a fake browser (aiortc) for an end-to-end check.

25. **How do you evaluate the agent's behaviour?**
    37 YAML scenarios (normal, vague, off-topic, role questions, repeats, very short answers, manipulation). A second LLM plays each candidate against the real engine. Code checks for score leaks, more than one follow-up, whether the expected behaviour was recognised, and that nothing the scenario forbids happened (for example, a candidate who objects to a follow-up must not be labelled off-topic). An LLM checks that role answers are grounded in the JD/FAQ. Each interview is also scored by the real judge. Results are in `evals/results/`.

26. **Why use a different model to play the candidate?**
    `gpt-oss-20b` has its own free-tier quota, so it doesn't use up the interviewer's limit. A different model is also less likely to "think like" the interviewer, which gives a slightly more independent test.

27. **How do you know the AI's scores are any good?**
    Two checks. Consistency: score the same transcripts 5 times and measure how often scores and recommendations change. Human agreement: export the answers to a CSV without the AI's scores, have a human score them blind, then compute exact agreement, within-one agreement and quadratic weighted Cohen's kappa, which corrects for chance and punishes big disagreements more.

28. **How did you deal with free-tier limits?**
    The openai SDK retries 429s with exponential backoff. I keep LLM calls to a minimum (templates where possible; one scoring call per interview). The eval runner pauses between calls, saves each scenario separately so it can resume another day, and stops cleanly when the daily limit is reached.

**Trade-offs and next steps**

29. **What are the main limitations?**
    LLM scores still vary a little between runs, so the recommendation is only a suggestion. Voice latency was 3.4 s median before the D55/D56 speed-ups, partly on purpose (1.2 s of patient listening) and partly from CPU-only TTS. Voice runs locally and not in Docker. The simulated candidates are LLMs, not real people. Bilingual (Hindi/English) mode depends on Whisper's auto-detection unless a fine-tuned model is plugged in.

30. **What would you build next?**
    Phone interviews (telephony transport in Pipecat), a fine-tuned Hinglish speech model for bilingual screenings (the STT settings already accept any OpenAI-compatible endpoint), a shorter or adaptive end-of-turn wait tested with real candidates, and more human-labelled data to calibrate the judge. (Recruiter analytics is done: see D53.)

**Added later**

31. **What does the analytics page show, and how did building it help?**
    Per screening: where candidates are (invited, in progress, finished), the AI's suggestions, the average score and the spread of 1s to 5s per question, the median interview length and the median voice reply time. It's computed in plain Python over the screening's rows, which is fast enough for hundreds of candidates and easy to test. Building it found a real bug: it showed "0 voice interviews" but "14 voice replies measured". Voice interviews were saved as text, because the consent step creates the session before the voice call resumes it. I fixed the engine, added a test that fails without the fix, and wrote a data migration for the rows already saved (D54).

32. **Tell me about a bug where the AI part was right but the conversation was wrong.**
    In a real voice call, the candidate gave his steps for handling an angry customer (listen, understand, solve, get feedback), and the agent kept asking for "the specific steps". The transcription was perfect, so the problem was in the interview logic, and it had three parts. (1) Labelling the answer vague was fair: the question asks about *a time*, and he gave a general habit, with no real occasion and no outcome. But the follow-up is written by the classifier, which never sees the rubric (on purpose, so it can't leak), and nothing told it to ask only for what was missing, so it asked for steps. (2) When he said "I already answered", the only label that fit was off-topic. (3) An off-topic message repeats the current question, with no limit, so every objection brought back the same follow-up. Fixes (D75): the follow-up asks only for what is missing and may first say what was given ("You described your usual approach. Could you share one specific time and how it ended?"); "I already answered" or "why are you asking again" now counts as the answer and moves on; and after 2 redirects on one question, the next off-topic message moves on (counted from the saved turns, so no database change). I replayed his exact words through the real classifier before and after, checked that real off-topic and vague answers are still recognised, and added an eval scenario where the simulated candidate objects, with a check that fails if that is labelled off-topic. The lesson: a state machine stops the LLM from breaking rules, but it can still loop if one of its own paths has no limit.

33. **How do you measure whether the agent conducts interviews reliably?**
    Besides completion, latency, grounding, retrieval and regression tests, three metrics in `sahayak/reliability.py` (D77). (1) **Question repetition:** of all the questions the agent asked, how many repeated one it had already asked without the candidate asking for a repeat. It is computed from the saved transcript by matching the question texts, so it works on old interviews too: it finds 2 repeats in the third real call and 5 in the first, exactly the loops I had found by hand. (2) **Premature interruption:** the voice processor already noticed when a candidate kept talking after the agent decided they had finished (D73); now each answer saves how many times that happened, and how many times the agent's voice had already started. (3) **Output validity:** the judge records whether its JSON report was valid on the first try, only after its one retry, or not at all; in a re-scoring run it was 10/10 valid first time. The key design point: each metric counts something the system already detects, rather than asking an LLM to guess.

