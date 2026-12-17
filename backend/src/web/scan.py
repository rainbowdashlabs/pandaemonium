import json
import uuid
from dataclasses import replace
from urllib.parse import urlsplit

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

from db.engine import SessionFactory
from recognition.detection import decode_image
from recognition.scan import ScanEvent, SheetScan, fingerprint
from recognition.search import Candidate, Recognition, recognise_free, recognise_images
from recognition.sheet import find_sheet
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
            "image_normal": candidate.image_normal, "basic_land": candidate.basic_land}


def _printing_mode(text: str | None) -> str | None:
    """The booking mode of a text message `{"printing": "keep" | "none"}`, None for anything else."""
    try:
        message = json.loads(text or "")
    except ValueError:
        return None
    mode = message.get("printing") if isinstance(message, dict) else None
    return mode if mode in ("keep", "none") else None


def _location(value: str | None) -> int | None:
    """The location id of the query parameter; None for none; raises ValueError for anything else."""
    if value is None or value == "":
        return None
    if not value.isdigit():
        raise ValueError(value)
    return int(value)


def _recognise_slots(session, embedder, frame,
                     scan: SheetScan) -> tuple[str | None, list[Recognition], list[np.ndarray | None]]:
    """
    The recognition of every slot in view: on a scan sheet one per slot (empty slots without
    candidates, settled slots from their last search, the rest searched in one batch); without a
    sheet the single card held up, or nothing while a sheet seen moments ago is out of sight.
    Returns the sheet's template name (None without a sheet) and the fingerprints of the slots
    searched in this frame as well.
    """
    sheet = find_sheet(frame)
    if sheet is None:
        if scan.sheet_recent:
            return None, [], []
        return None, [recognise_free(session, embedder, frame)], [None]
    name = sheet.template.name
    recognitions: list[Recognition | None] = []
    prints: list[np.ndarray | None] = []
    searched = []
    for index, slot in enumerate(sheet.slots):
        if not slot.occupied:
            recognitions.append(Recognition(corners=slot.corners, candidates=[], margin=0.0))
            prints.append(None)
            continue
        print_ = fingerprint(slot.image)
        settled = scan.settled(name, index, print_)
        if settled is not None:
            recognitions.append(replace(settled, corners=slot.corners))
            prints.append(None)
        else:
            recognitions.append(None)
            prints.append(print_)
            searched.append((index, slot))
    found = recognise_images(session, embedder, [(slot.image, slot.corners) for _, slot in searched])
    for (index, _), recognition in zip(searched, found):
        recognitions[index] = recognition
    return name, recognitions, prints


def _scan_frame(user_id: int, location_id: int | None, data: bytes, embedder, scan: SheetScan,
                keep_printing: bool) -> dict:
    """
    Recognises one frame, feeds the per-slot trackers and, for each accepted card, adds one copy
    to the collection: of its most similar printing with `keep_printing` or for a basic land, else
    without a printing, so reprints of a card share one entry. Returns the message for the scan page.
    """
    frame = decode_image(data)
    if frame is None:
        return {"type": "error", "detail": "recognition.unreadable"}
    try:
        return _scan_recognised(user_id, location_id, frame, embedder, scan, keep_printing)
    except CollectionRejected as rejected:
        return {"type": "error", "detail": str(rejected)}


def _scan_recognised(user_id: int, location_id: int | None, frame, embedder, scan: SheetScan,
                     keep_printing: bool) -> dict:
    """The body of `_scan_frame` in one transaction: a rejected add rolls back every add of the frame."""
    with SessionFactory.begin() as session:
        template, recognitions, prints = _recognise_slots(session, embedder, frame, scan)
        views, decisions = scan.observe(template, recognitions, prints)
        added, reviews = [], []
        for decision in decisions:
            if decision.event == ScanEvent.ACCEPTED:
                best = decision.candidates[0]
                printing_id = best.printing_id if keep_printing or best.basic_land else None
                entry = add_cards(session, user_id, best.oracle_id, 1, location_id, printing_id)
                added.append({"slot": decision.slot, "entry_id": entry.id, "quantity": entry.quantity,
                              "set_code": best.set_code if printing_id else None, "card": _candidate(best)})
            else:
                reviews.append({"slot": decision.slot, "review_id": str(uuid.uuid4()),
                                "candidates": [_candidate(candidate) for candidate in decision.candidates]})
        return {
            "type": "frame",
            "width": frame.shape[1],
            "height": frame.shape[0],
            "template": template,
            "slots": [{"corners": view.recognition.corners, "status": view.status.value,
                       "best": _candidate(view.recognition.candidates[0]) if view.recognition.candidates else None}
                      for view in views],
            "added": added,
            "reviews": reviews,
        }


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
    one JSON message per frame back: `frame` with the scan sheet in view (`template`, None without
    one, and no slots while a sheet seen moments ago is out of sight), each slot's outline, best card and status (empty, seen, counted, review; a single slot
    without a sheet), the cards just added to the collection at the session's location (`added`)
    and the cards to choose by hand (`reviews`), each naming its slot; or why a frame could not be
    handled (`error`). The location is the query parameter
    `location` (an id; missing for none). Cards are booked without a printing unless
    `printing=keep` (basic lands always keep theirs); a text message `{"printing": "keep" | "none"}`
    switches this mid-scan without losing which cards were counted. With `mode=setup` nothing is scanned: each frame of an
    empty scan sheet is answered with the camera setup checks (`setup`). The session must be signed in and the page served from
    this host or an allowed origin; each frame checks the session again, so a sign-out or
    deactivation ends the scan. Any other text message ends it as well.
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
    keep_printing = websocket.query_params.get("printing") == "keep"
    scan_state = SheetScan(settings.recognition_min_margin)
    embedder = websocket.app.state.embedder
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data is None:
                printing = _printing_mode(message.get("text"))
                if printing is None:
                    await websocket.close(code=POLICY_VIOLATION)
                    return
                keep_printing = printing == "keep"
                continue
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
                                                                  scan_state, keep_printing))
    except WebSocketDisconnect:
        return
