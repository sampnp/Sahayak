"""The FastAPI app. Run it with:

    .venv\\Scripts\\python -m uvicorn sahayak.api.main:app --reload

Interactive API docs: http://localhost:8000/docs
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pipecat_ai_prebuilt.frontend import PipecatPrebuiltUI

from sahayak.api import auth, candidates, interview, screenings, voice
from sahayak.db import current_database_url
from sahayak.migrate import upgrade_database


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Create or update the tables before the first request.
    upgrade_database(current_database_url())
    yield
    await voice.close_voice_connections()


app = FastAPI(
    title="Sahayak API",
    description="AI first-round screening interviews. The recruiter always makes the final decision.",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(auth.router)
app.include_router(screenings.router)
app.include_router(candidates.router)
app.include_router(interview.router)
app.include_router(voice.router)
# Pipecat's ready-made browser client for voice interviews (static files).
app.mount("/voice-client", PipecatPrebuiltUI, name="voice-client")


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}
