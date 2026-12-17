import uuid
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

from db.engine import SessionFactory
from recognition.detection import decode_image
from recognition.scan import ScanEvent, ScanTracker
from recognition.search import Candidate, recognise
from recognition.setup import assess
from services.collection import CollectionRejected, add_cards, own_location
from services.sessions import resolve_session
from web.auth import COOKIE
from web.recognition import MAX_IMAGE_BYTES
from web.settings import settings

router = APIRouter(tags=["scan"])

POLICY_VIOLATION = 1008
TOO_BIG = 1009


def _trusted_origin(websocket: WebSocket) -> bool:
    """
    Whether the page that opened the socket is served from this host or from an origin allowed in
    CORS_ORIGINS; blocks cross-site socket hijacking, which the header check of HTTP requests does
    not cover.
    """
    origin = websocket.headers.get("origin")
    host = websocket.headers.get("host")
    if not origin:
        return False
    return urlsplit(origin).netloc == host or origin.rstrip("/") in settings.origins


def _signed_in_user_id(websocket: WebSocket) -> int | None:
    with SessionFactory.begin() as session:
        user = resolve_session(session, websocket.cookies.get(COOKIE))
        return user.id if user else None


def _allowed_user_id(websocket: WebSocket, location_id: int | None) -> int | None:
    """The signed-in user's id if the location is theirs (or none), else None."""
    user_id = _signed_in_user_id(websocket)
    if user_id is None:
        return None
    try:
        with SessionFactory() as session:
            own_location(session, user_id, location_id)
    except CollectionRejected:
        return None
    return user_id


def _candidate(candidate: Candidate) -> dict:
    return {"oracle_id": candidate.oracle_id, "name": candidate.name, "similarity": round(candidate.similarity, 4),
            "printing_id": candidate.printing_id, "set_code": candidate.set_code,
            "image_normal": candidate.image_normal}


def _location(value: str | None) -> int | None:
    """The location id of the query parameter; None for none; raises ValueError for anything else."""
    if value is None or value == "":
        return None
    if not value.isdigit():
        raise ValueError(value)
    return int(value)


def _scan_frame(user_id: int, location_id: int | None, data: bytes, embedder, tracker: ScanTracker) -> dict:
    """
    Recognises one frame, feeds the tracker and, for an accepted card, adds one copy of its most
    similar printing to the collection. Returns the message for the scan page.
    """
    frame = decode_image(data)
    if frame is None:
        return {"type": "error", "detail": "recognition.unreadable"}
    with SessionFactory.begin() as session:
        recognition = recognise(session, embedder, frame)
        outcome = tracker.observe(recognition)
        message = {
            "type": "frame",
            "corners": recognition.corners,
            "width": frame.shape[1],
            "height": frame.shape[0],
            "best": _candidate(recognition.candidates[0]) if recognition.candidates else None,
        }
        if outcome.event == ScanEvent.ACCEPTED:
            best = outcome.candidates[0]
            try:
                entry = add_cards(session, user_id, best.oracle_id, 1, location_id, best.printing_id)
            except CollectionRejected as rejected:
                return {"type": "error", "detail": str(rejected)}
            message.update(type="added", entry_id=entry.id, quantity=entry.quantity, card=_candidate(best))
        elif outcome.event == ScanEvent.REVIEW:
            message.update(type="review", review_id=str(uuid.uuid4()),
                           candidates=[_candidate(candidate) for candidate in outcome.candidates])
        return message


def _setup_frame(data: bytes) -> dict:
    """Checks the camera setup on one frame of an empty scan sheet and returns the message for the scan page."""
    frame = decode_image(data)
    if frame is None:
        return {"type": "error", "detail": "recognition.unreadable"}
    setup = assess(frame)
    return {"type": "setup", "ready": setup.ready, "width": frame.shape[1], "height": frame.shape[0],
            "slots": setup.slots,
            "checks": [{"code": check.code, "status": check.status, "params": check.params} for check in setup.checks]}


@router.websocket("/scan")
async def scan(websocket: WebSocket) -> None:
    """
    A scan session: the page sends camera frames as binary JPEG messages, one at a time, and gets
    one JSON message per frame back: where the card is and what it looks like (`frame`), a card
    just added to the collection at the session's location (`added`), or a card to choose by hand
    (`review`), or why a frame could not be handled (`error`). The location is the query parameter
    `location` (an id; missing for none). With `mode=setup` nothing is scanned: each frame of an
    empty scan sheet is answered with the camera setup checks (`setup`). The session must be signed in and the page served from
    this host or an allowed origin; each frame checks the session again, so a sign-out or
    deactivation ends the scan. A text message ends it as well.
    """
    if not _trusted_origin(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return
    try:
        location_id = _location(websocket.query_params.get("location"))
    except ValueError:
        await websocket.close(code=POLICY_VIOLATION)
        return
    user_id = await run_in_threadpool(_allowed_user_id, websocket, location_id)
    if user_id is None:
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    setup = websocket.query_params.get("mode") == "setup"
    tracker = ScanTracker(settings.recognition_min_margin)
    embedder = websocket.app.state.embedder
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data is None:
                await websocket.close(code=POLICY_VIOLATION)
                return
            if len(data) > MAX_IMAGE_BYTES:
                await websocket.close(code=TOO_BIG)
                return
            if await run_in_threadpool(_signed_in_user_id, websocket) != user_id:
                await websocket.close(code=POLICY_VIOLATION)
                return
            if setup:
                await websocket.send_json(await run_in_threadpool(_setup_frame, data))
            else:
                await websocket.send_json(await run_in_threadpool(_scan_frame, user_id, location_id, data, embedder,
                                                                  tracker))
    except WebSocketDisconnect:
        return
