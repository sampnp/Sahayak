"""Voice interview endpoints: our own candidate voice page plus WebRTC signalling.

How a voice session starts:
1. The candidate page links to GET /voice/{token}, which serves our voice page
   (sahayak/voice/static/voice.html). The page reads the interview info from
   GET /interview/{token}, the same endpoint the text chat uses.
2. When the candidate clicks Start, the page calls POST /voice/{token}/session. We check the
   link, consent and status, and return a one-time voice session id for that candidate.
3. The page sends its WebRTC offer to POST /voice/sessions/{id}/offer. Pipecat's request
   handler answers it, and once the connection exists we start the voice pipeline.
4. During the call, the page measures how long the candidate waited for each reply and sends
   it to POST /voice/{token}/latency (D67).
"""

import asyncio
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.request_handler import SmallWebRTCRequest, SmallWebRTCRequestHandler
from pydantic import BaseModel, Field
from sqlalchemy import select

from sahayak.api.deps import DbDep
from sahayak.api.interview import get_candidate_by_token
from sahayak.models import CandidateStatus, InterviewSession, Turn
from sahayak.voice.bot import run_voice_interview

router = APIRouter(tags=["voice interview"])

STATIC_DIR = Path(__file__).resolve().parent.parent / "voice" / "static"
webrtc_handler = SmallWebRTCRequestHandler()
voice_sessions: dict[str, int] = {}  # voice session id -> candidate id (in memory, local app)
_running_bots: set[asyncio.Task] = set()  # keep references so tasks aren't garbage-collected


class WebRTCOffer(BaseModel):
    """What the browser sends: its session description (SDP), which lists its audio and network details."""

    sdp: str
    type: str


class BrowserLatency(BaseModel):
    """Measured by the voice page: candidate's microphone went quiet -> agent's voice audible."""

    # Limits keep obviously broken measurements out (a tab in the background, a clock jump).
    ms: float = Field(gt=0, le=60_000)


@router.get("/voice/{token}", include_in_schema=False)
def voice_page(token: str) -> FileResponse:
    """The candidate's voice page. All checks happen in the API calls the page makes."""
    return FileResponse(STATIC_DIR / "voice.html")


@router.post("/voice/{token}/session")
def start_voice_session(token: str, db: DbDep) -> dict[str, str]:
    """Create a one-time voice session id for the candidate with this link."""
    candidate = get_candidate_by_token(token, db)
    if candidate.consent is None:
        raise HTTPException(status_code=403, detail="Please accept the notice on the interview page first")
    if candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED):
        raise HTTPException(status_code=409, detail="This interview is already finished")
    session_id = str(uuid.uuid4())
    voice_sessions[session_id] = candidate.id
    return {"session_id": session_id}


@router.post("/voice/sessions/{session_id}/offer")
async def webrtc_offer(session_id: str, offer: WebRTCOffer) -> Any:
    """Answer the browser's WebRTC offer and start the voice pipeline for that candidate."""
    # pop: each session id works once, so an old id can't start a second call.
    candidate_id = voice_sessions.pop(session_id, None)
    if candidate_id is None:
        raise HTTPException(status_code=404, detail="Unknown or already used voice session")
    request = SmallWebRTCRequest(sdp=offer.sdp, type=offer.type)

    async def on_connection(connection: SmallWebRTCConnection) -> None:
        bot = asyncio.create_task(run_voice_interview(connection, candidate_id))
        _running_bots.add(bot)
        bot.add_done_callback(_running_bots.discard)

    return await webrtc_handler.handle_web_request(request=request, webrtc_connection_callback=on_connection)


@router.post("/voice/{token}/latency")
def save_browser_latency(token: str, body: BrowserLatency, db: DbDep) -> dict[str, bool]:
    """Save the browser's measurement on the agent reply that was just spoken.

    The reply is saved before it is spoken, so when its first audio plays it is the latest
    agent turn. Only the first number counts: a repeat (or a second tab) can't overwrite it.
    The number is a measurement only; nothing in scoring or the interview uses it.
    """
    candidate = get_candidate_by_token(token, db)
    if candidate.consent is None:
        raise HTTPException(status_code=403, detail="Please accept the notice on the interview page first")
    turn = db.scalar(
        select(Turn)
        .join(InterviewSession)
        .where(InterviewSession.candidate_id == candidate.id, Turn.speaker == "agent")
        .order_by(Turn.id.desc())
        .limit(1)
    )
    if turn is None or turn.latency_browser_ms is not None:
        return {"saved": False}
    turn.latency_browser_ms = round(body.ms, 1)
    db.commit()
    return {"saved": True}


async def close_voice_connections() -> None:
    """Called when the API shuts down."""
    await webrtc_handler.close()
