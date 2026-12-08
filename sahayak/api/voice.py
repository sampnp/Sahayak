"""Voice interview endpoints, connecting Pipecat's prebuilt browser client to our pipeline.

How a voice session starts:
1. The candidate page links to GET /voice/{token}. We check the link and consent, store the
   token in a short-lived cookie, and redirect to the prebuilt client at /voice-client/.
2. The prebuilt client calls POST /start (a fixed path in that client). We read the cookie,
   create a voice session id and remember which candidate it belongs to.
3. The client sends its WebRTC offer to /sessions/{id}/api/offer. Pipecat's request handler
   answers it, and once the connection exists we start the voice pipeline for that candidate.
"""

import asyncio
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.request_handler import (
    IceCandidate,
    SmallWebRTCPatchRequest,
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)

from sahayak.api.deps import DbDep
from sahayak.api.interview import get_candidate_by_token
from sahayak.models import CandidateStatus
from sahayak.voice.bot import run_voice_interview

router = APIRouter(tags=["voice interview"])

VOICE_COOKIE = "sahayak_voice_token"
webrtc_handler = SmallWebRTCRequestHandler()
voice_sessions: dict[str, int] = {}  # voice session id -> candidate id (in memory, local app)
_running_bots: set[asyncio.Task] = set()  # keep references so tasks aren't garbage-collected


@router.get("/voice/{token}", include_in_schema=False)
def open_voice_interview(token: str, db: DbDep) -> RedirectResponse:
    candidate = get_candidate_by_token(token, db)
    if candidate.consent is None:
        raise HTTPException(status_code=403, detail="Please accept the notice on the interview page first")
    if candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED):
        raise HTTPException(status_code=409, detail="This interview is already finished")
    response = RedirectResponse("/voice-client/")
    # httponly: page scripts can't read it; samesite=strict: other sites can't send it.
    response.set_cookie(VOICE_COOKIE, token, max_age=3600, httponly=True, samesite="strict")
    return response


@router.get("/status", include_in_schema=False)
def voice_status() -> dict[str, list[str]]:
    """The prebuilt client asks which transports exist and lists only these in its menu.

    We only support SmallWebRTC ("webrtc"); Daily, LiveKit, Twilio, etc. need other services.
    """
    return {"transports": ["webrtc"]}


@router.post("/start", include_in_schema=False)
def start_voice_session(request: Request, db: DbDep) -> dict[str, Any]:
    """Called by the prebuilt client. Ties a new voice session to the candidate in the cookie."""
    token = request.cookies.get(VOICE_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Open the voice interview from your interview link")
    candidate = get_candidate_by_token(token, db)
    if candidate.consent is None:
        raise HTTPException(status_code=403, detail="Consent is required")
    if candidate.status in (CandidateStatus.COMPLETED, CandidateStatus.SCORED):
        # The prebuilt client may try to reconnect after the call ends: don't start a new call.
        raise HTTPException(status_code=409, detail="This interview is already finished")
    session_id = str(uuid.uuid4())
    voice_sessions[session_id] = candidate.id
    return {"sessionId": session_id}


@router.post("/sessions/{session_id}/api/offer", include_in_schema=False)
async def webrtc_offer(session_id: str, request: Request) -> Any:
    candidate_id = voice_sessions.get(session_id)
    if candidate_id is None:
        raise HTTPException(status_code=404, detail="Unknown voice session")
    body = await request.json()
    offer = SmallWebRTCRequest(
        sdp=body["sdp"], type=body["type"], pc_id=body.get("pc_id"), restart_pc=body.get("restart_pc")
    )

    async def on_connection(connection: SmallWebRTCConnection) -> None:
        bot = asyncio.create_task(run_voice_interview(connection, candidate_id))
        _running_bots.add(bot)
        bot.add_done_callback(_running_bots.discard)

    return await webrtc_handler.handle_web_request(request=offer, webrtc_connection_callback=on_connection)


@router.patch("/sessions/{session_id}/api/offer", include_in_schema=False)
async def webrtc_ice_candidates(session_id: str, request: Request) -> dict[str, str]:
    """The browser sends extra network candidates (ICE) after the offer."""
    if session_id not in voice_sessions:
        raise HTTPException(status_code=404, detail="Unknown voice session")
    body = await request.json()
    patch = SmallWebRTCPatchRequest(
        pc_id=body["pc_id"], candidates=[IceCandidate(**candidate) for candidate in body.get("candidates", [])]
    )
    await webrtc_handler.handle_patch_request(patch)
    return {"status": "success"}


async def close_voice_connections() -> None:
    """Called when the API shuts down."""
    await webrtc_handler.close()
