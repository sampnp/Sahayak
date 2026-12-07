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
| `scripts/check_llm.py` | Makes one tiny LLM call and checks the speech-to-text model exists | Confirms your Groq key works before building on it | `config.py`, Groq API |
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
