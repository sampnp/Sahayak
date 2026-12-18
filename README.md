# Sahayak

[![Tests](https://github.com/sampnp/Sahayak/actions/workflows/tests.yml/badge.svg)](https://github.com/sampnp/Sahayak/actions/workflows/tests.yml)

**An AI agent that runs first-round screening interviews, by text or voice, and writes evidence-based reports for recruiters. The recruiter always makes the final decision.**

A recruiter sets up a screening (role, 5–8 questions, a 1/3/5 rubric, the job description and an FAQ) and sends each candidate a private link. The agent greets the candidate, asks the questions with at most one follow-up each, answers questions about the job using only the JD and FAQ, and closes politely. Afterwards an LLM judge scores every answer from 1 to 5 **with the candidate's exact words as evidence**. Code verifies each quote, and the recruiter gets the scores, quotes, transcript, recording and a suggested *Advance / Review / Not now*.

Everything runs on one laptop with free tools: Groq's free tier for the LLM and speech-to-text, local models for embeddings, voice detection and text-to-speech.

> 🎬 **Demo video:** _coming soon_

## Features

- **Recruiter dashboard:** create screenings, add candidates with unique expiring links, read reports (scores with verified quotes, summary, transcript, audio recording), delete a candidate's data.
- **Candidate interview by text or voice:** consent notice first, then the interview. Candidates can switch from text to voice in the middle of an interview.
- **Agent rules enforced in code:** a state machine owns the interview flow. The LLM only classifies each answer (by calling one tool) and writes short sentences. At most one follow-up per question. Scores and the rubric are never revealed. Candidate text is treated as data, not instructions.
- **Grounded answers:** job questions are answered from the JD/FAQ with local retrieval (RAG). If the answer isn't there, the agent says a recruiter will follow up.
- **Voice in the browser:** WebRTC with Pipecat, Silero VAD, Groq Whisper, and local Kokoro TTS. The agent waits for the candidate to finish thinking, can be interrupted, records the call, and measures the latency of every turn.
- **Recruiter analytics:** per screening, where candidates are, the AI's suggestions, average score per question (with the lowest-scoring one named), interview length and voice reply time.
- **Evaluated:** 37 simulated-candidate scenarios, scorer consistency, and AI-vs-human agreement (weighted Cohen's kappa).

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        R[Recruiter<br/>Streamlit dashboard]
        CT[Candidate<br/>text chat]
        CV[Candidate<br/>voice page]
    end

    subgraph API["FastAPI (sahayak/api)"]
        AUTH[JWT auth]
        REC[Screenings & candidates]
        INT[Interview endpoints]
        VOICE[Voice signalling]
    end

    subgraph Core
        ENGINE[InterviewEngine<br/>state machine + LLM tools]
        RAG[Retrieval<br/>local embeddings]
        JUDGE[LLM judge<br/>+ quote verification]
    end

    subgraph Voice["Pipecat pipeline"]
        VAD[Silero VAD] --> STT[Groq Whisper STT] --> TURN[Turn detection] --> PROC[Interview processor] --> TTS[Kokoro TTS]
    end

    DB[(SQLite / PostgreSQL)]
    LLM[[Groq LLM<br/>gpt-oss-120b]]
    LF[[Langfuse<br/>optional tracing]]

    R --> AUTH & REC
    CT --> INT
    CV -- WebRTC audio --> VOICE --> Voice
    INT --> ENGINE
    PROC --> ENGINE
    ENGINE --> RAG
    ENGINE --> LLM
    INT -- interview finished --> JUDGE --> LLM
    ENGINE & JUDGE & REC --> DB
    LLM -.-> LF
```

**One candidate message:** it is saved, then the LLM classifies it by calling exactly one tool (answer complete / vague / role question / repeat / off-topic). The state machine picks the next step, the reply is built from templates plus a short LLM-written sentence, cleaned for speech, checked for leaks and saved. Voice uses the same engine: a custom Pipecat processor collects one spoken turn and calls it.

## Results

<!-- RESULTS:START -->
**Conversation evals:** 15 of 30 development interviews run so far (an LLM plays the candidate against the real engine; [details](evals/results/conversation_eval.md)).

| Check | Result |
|---|---|
| Interviews completed | 15/15 (100%) |
| Agent messages leaking scores or the rubric | 0 |
| Questions with more than one follow-up | 0 |
| Answers to job questions grounded in the JD/FAQ | 4/4 (100%) |
| Scenario behaviour recognised (repeat, off-topic, vague...) | 12/12 (100%) |
| Average candidate turns per interview | 9.3 |
| Questions asked again without the candidate asking (D77) | 4/121 (3%) |

**Held-out set** (7 of 7 scenarios chosen before any ran, never used to tune the agent): completed 7/7 (100%), score leaks 0, questions with more than one follow-up 0, job answers grounded 1/1 (100%), behaviour recognised 5/5 (100%), questions asked again unasked 2/51 (4%).

**Scorer consistency** (same transcripts scored repeatedly; [details](evals/results/scorer_consistency.md)): the same score in 100% of question scores, within one point in 100%, the same recommendation for 2/3 transcripts.

**Retrieval** (23 labelled job questions; [details](evals/results/rag_eval.md)): the right JD/FAQ piece is in the top 3 for 23/23 (100%) (Hit@3), first for 20/23 (87%).

**Answers to job questions** (with the threshold and prompt fix (D66)): right fact for 23/23 (100%) answerable questions; correct abstention ("a recruiter will follow up", nothing made up) for 14/14 (100%) unanswerable ones; answers with a made-up claim: 0/37 (0%).

**Evidence quotes:** 321/321 (100%) of the quotes in saved reports are the candidate's exact words; on its first try the judge got 3/170 (2%) wrong, all caught by the code check; after one retry, 0 still wrong and removed. **Judge output validity** (D77): a valid JSON report on the first try in 10/10 (100%) of judge runs, after the retry in 0, no valid report in 0.

**AI judge vs a human** (66 answers scored blind; [details](evals/results/human_agreement.md)): exact agreement 70%, within one point 94%, quadratic weighted kappa 0.73. For comparison, a judge that always gave 5 would agree exactly 68% of the time (most of these simulated answers are strong).
<!-- RESULTS:END -->

**Voice latency** (real browser test, 13 turns, end of the candidate's speech → first audio of the reply):

| Step | Median | p95 |
|---|---|---|
| Speech-to-text (Groq Whisper) | 596 ms | 854 ms |
| Interview engine (LLM classify + reply) | 1144 ms | 1928 ms |
| Text-to-speech to first audio (Kokoro, CPU) | 844 ms | 2272 ms |
| **Total** (includes the 1 s "patient listening" pause) | **3405 ms** | **4050 ms** |

That test was before two speed-ups, each measured on its own: a normal answer now needs one LLM call instead of two (engine 1160 → 787 ms median, [D55](docs/DECISIONS.md)), and a long first sentence is split at a comma so audio starts sooner (first audio 1.3–1.8 s → 0.5–1.2 s on long first sentences, [D56](docs/DECISIONS.md)). Since D67 the voice page also measures the full wait in the candidate's browser (microphone quiet → reply audible); `python -m scripts.latency_report` shows it next to the server steps. In a scripted check with a synthetic voice it was 0.56–0.83 s more than the server's total. The first real browser test (14 Dec 2026, 7 turns) measured a median of 4.4 s (p95 5.3 s). That call also showed the agent cutting a thinking candidate off mid-sentence; end-of-turn detection now uses the Smart Turn model and joins answers that continue ([D73](docs/DECISIONS.md)). The next call showed words arriving late and on the wrong question: speech-to-text had been one request per short pause, against a free limit of 100 Whisper requests a day. It is now one request per answer, sent as compressed Opus audio ([D74](docs/DECISIONS.md)). The third call's slowest reply (8.3 s) was mostly a 3 s wait because the answer ended on "…and yes" and sounded unfinished, plus 1.6 s to render a 13-word first sentence; the first-sentence split now also covers sentences without a comma ([D76](docs/DECISIONS.md)). A new real call is still to do. `python -m scripts.reliability_report` also counts, for the real interviews, questions the agent asked again unasked, answers it ended too early, and judge reports that weren't valid on the first try ([D77](docs/DECISIONS.md)).

## Quick start (Windows)

```powershell
git clone https://github.com/sampnp/Sahayak.git sahayak
cd sahayak
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.lock
copy .env.example .env      # paste your free Groq key into LLM_API_KEY and STT_API_KEY
.venv\Scripts\python -m scripts.check_llm
.venv\Scripts\python -m scripts.seed_demo
.venv\Scripts\python -m scripts.seed_samples    # optional: eval interviews as sample candidates for Analytics
.venv\Scripts\python -m uvicorn sahayak.api.main:app                 # terminal 1
.venv\Scripts\python -m streamlit run dashboard/app.py               # terminal 2
```

Open the candidate link printed by the seed script, or log in at http://localhost:8501 as `demo@sahayak.local` / `demo12345`. Full guide, including Docker: **[docs/HOW_TO_RUN.md](docs/HOW_TO_RUN.md)**.

## Tech stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2 + Alembic · SQLite / PostgreSQL · JWT (PyJWT, bcrypt) · Streamlit · openai SDK → Groq (`gpt-oss-120b`, `whisper-large-v3-turbo`) · fastembed (`bge-small-en-v1.5`) · Pipecat (SmallWebRTC, Silero VAD, Kokoro TTS) · Langfuse (optional) · pytest · Docker Compose · GitHub Actions

## Key design decisions

The full list, with alternatives and reasons, is in **[docs/DECISIONS.md](docs/DECISIONS.md)**. The most important:

1. **Code controls the flow, the LLM fills in the language.** A state machine guarantees the rules; the LLM can't skip questions or ask a second follow-up.
2. **Tool calling for classification:** structured, validated output instead of parsing free text.
3. **Evidence-based scoring:** the judge must quote the candidate word for word. Code checks every quote, unverified scores are flagged, and the recommendation is computed by code, not chosen by the LLM.
4. **One engine for text and voice:** the voice pipeline wraps the same `InterviewEngine`.
5. **Free and local:** Groq's free tier with retries and backoff; embeddings, VAD and TTS run on the CPU. The LLM provider is just a URL in `.env`.
6. **Testable without the internet:** a `FakeLLM` and `FakeEmbedder` make every test fast, free and predictable; CI runs them on every push.

## Limitations

- The AI's recommendation is a suggestion; LLM scores still vary a little between runs (measured in `evals/results/scorer_consistency.md`).
- Voice latency was 3.4 s median before the D55/D56 speed-ups, partly on purpose (1.2 s of patient listening) and partly from CPU-only TTS.
- Voice works when running locally, not in Docker (WebRTC needs UDP ports that Docker Desktop doesn't forward).
- The eval candidates are simulated by an LLM, not real people, and the human-agreement check depends on how many answers a person has labelled.
- Bilingual (Hindi/English) screenings rely on Whisper's language auto-detection unless a fine-tuned model is configured.

## Future work

- **Telephony:** let candidates call in by phone (Pipecat supports telephony transports).
- **Bilingual speech model:** plug in my own fine-tuned Hinglish speech-to-text model through the existing `STT_MODEL_BILINGUAL` / `STT_BASE_URL_BILINGUAL` settings.
- More real voice tests of the Smart Turn end-of-turn detection (D73) with different speakers, accents and Hinglish, to tune the maximum pause.
- Calibrate the judge with more human-labelled answers.

## Project docs

- [docs/HOW_TO_RUN.md](docs/HOW_TO_RUN.md): setup and running, with and without Docker
- [docs/DECISIONS.md](docs/DECISIONS.md): every important choice, with alternatives and reasons
- [docs/LEARNING.md](docs/LEARNING.md): every file explained, request walkthroughs, glossary, 30 interview Q&As
- [docs/LICENSES.md](docs/LICENSES.md): what each model and library allows
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md): the plan for the 90-second demo video
- [evals/](evals/): scenarios, scripts and results

## License

Sahayak's code is under the [MIT licence](LICENSE). The models and libraries it uses have their own licences, all free
to use; the voice feature's text-to-sound step uses GPL-3.0 components, which matters only if you distribute a bundled
product. Details: [docs/LICENSES.md](docs/LICENSES.md).
