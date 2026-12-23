import asyncio
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import OperationalError

from db.captures import ScanCapture
from db.cards import Printing
from db.engine import SessionFactory
from recognition.detection import decode_image
from recognition.ocr import NameCheck
from recognition.scan import ScanEvent, SheetScan, fingerprint
from recognition.search import Candidate, Recognition, recognise_free, recognise_images
from recognition.sheet import find_sheet
from recognition.setup import assess
from services.captures import CHECKED, COUNTED, OPEN, store_capture
from services.deck_checks import CheckRejected, running_check, tick
from services.collection import CollectionRejected, add_cards, own_location
from services.deck_scan import scan_into_deck
from services.decks import DeckRejected, own_deck
from services.sessions import resolve_session
from web.auth import COOKIE
from web.recognition import MAX_IMAGE_BYTES, name_check
from web.settings import settings

router = APIRouter(tags=["scan"])

POLICY_VIOLATION = 1008
TOO_BIG = 1009


FRAME_OBSERVERS: list[Callable[[int, dict, SheetScan, bytes, float], None]] = []


def observed(user_id: int, answer: dict, scan: SheetScan, data: bytes, arrived_at: float) -> dict:
    """
    Shows a frame's answer, with the frame itself, to whatever watches the user's scans (the card
    sorter) and returns it, with the loop time the frame arrived at (before it was recognised).
    Called on the event loop by every socket that scans frames, so observers can drive their
    machines from the decisions, reach the scan's slots and look at the picture.
    """
    for observer in FRAME_OBSERVERS:
        observer(user_id, answer, scan, data, arrived_at)
    return answer


def trusted_origin(websocket: WebSocket) -> bool:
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


def signed_in_user_id(websocket: WebSocket) -> int | None:
    with SessionFactory.begin() as session:
        user = resolve_session(session, websocket.cookies.get(COOKIE))
        return user.id if user else None


def _allowed_user_id(websocket: WebSocket, location_id: int | None, deck_id: int | None,
                     check_id: int | None = None) -> int | None:
    """The signed-in user's id if the location (or none), the deck (if any) and the running check (if any) are theirs, else None."""
    user_id = signed_in_user_id(websocket)
    if user_id is None:
        return None
    try:
        with SessionFactory() as session:
            own_location(session, user_id, location_id)
            if deck_id is not None:
                own_deck(session, user_id, deck_id)
            if check_id is not None:
                running_check(session, user_id, check_id)
    except (CollectionRejected, DeckRejected, CheckRejected):
        return None
    return user_id


def candidate_view(candidate: Candidate) -> dict:
    """A candidate as the scan page shows it."""
    return {"oracle_id": candidate.oracle_id, "name": candidate.name, "similarity": round(candidate.similarity, 4),
            "printing_id": candidate.printing_id, "set_code": candidate.set_code,
            "image_normal": candidate.image_normal, "basic_land": candidate.basic_land,
            "printed_name": candidate.printed_name}


def details(recognition: Recognition) -> dict:
    """
    What the recognition of a slot rests on, for the scan page to show: the candidates with their
    similarity, the margin between the first two, and what OCR read on the name line with how sure
    it was and how closely that matched the card it decided for, and what it read in the collector
    line, with whether that decided the printing.
    """
    return {"candidates": [{"name": candidate.name, "printed_name": candidate.printed_name,
                            "set_code": candidate.set_code, "similarity": round(candidate.similarity, 4)}
                           for candidate in recognition.candidates],
            "margin": round(recognition.margin, 4),
            "read_name": recognition.read_name,
            "read_confidence": round(recognition.read_confidence, 4) if recognition.read_confidence is not None else None,
            "name_similarity": round(recognition.name_similarity, 4) if recognition.name_similarity is not None else None,
            "read_collector": recognition.read_collector,
            "printing_read": recognition.printing_read}


@dataclass
class Booking:
    """How the scan books cards: keeping printings or not, as foil or not, and, into a deck, taking copies from the stock or not."""

    keep_printing: bool = False
    from_stock: bool = True
    foil: bool = False


SETTINGS_VALUES = {"printing": ("keep", "none"), "stock": ("take", "add"), "foil": ("yes", "no")}


def apply_settings(text: str | None, booking: Booking) -> bool:
    """
    Applies a text message such as `{"printing": "keep" | "none", "stock": "take" | "add", "foil": "yes" | "no"}` to the
    booking; False (and nothing changed) for anything else.
    """
    try:
        message = json.loads(text or "")
    except ValueError:
        return False
    if not isinstance(message, dict) or not message or any(
            key not in SETTINGS_VALUES or value not in SETTINGS_VALUES[key] for key, value in message.items()):
        return False
    if "printing" in message:
        booking.keep_printing = message["printing"] == "keep"
    if "stock" in message:
        booking.from_stock = message["stock"] == "take"
    if "foil" in message:
        booking.foil = message["foil"] == "yes"
    return True


def query_id(value: str | None) -> int | None:
    """The id in a query parameter (a location's or a deck's); None for none; raises ValueError for anything else."""
    if value is None or value == "":
        return None
    if not value.isdigit():
        raise ValueError(value)
    return int(value)


def _keep(session, user_id: int, recognition: Recognition, outcome: str, model: str, template: str | None, slot: int,
          written: list[Path], frame, **details) -> ScanCapture | None:
    """Keeps the decision with its card image and the frame around it (see `store_capture`) while captures are switched on."""
    if not settings.captures_enabled:
        return None
    return store_capture(session, settings.captures_dir, user_id, recognition, outcome, model,
                         template=template, slot=slot if template else None, written=written, frame=frame, **details)


def _book(session, user_id: int, location_id: int | None, deck_id: int | None, best: Candidate,
          printing_id: str | None, booking: Booking) -> dict:
    """Books one accepted card and returns its part of the `added` list."""
    if deck_id is None:
        entry = add_cards(session, user_id, best.oracle_id, 1, location_id, printing_id, booking.foil)
        source = None
    else:
        scanned = scan_into_deck(session, user_id, own_deck(session, user_id, deck_id), best.oracle_id, printing_id,
                                 booking.from_stock, booking.foil)
        entry, source = scanned.entry, scanned.source
    printing = session.get(Printing, entry.printing_id) if entry.printing_id else None
    return {"entry_id": entry.id, "deck_id": deck_id, "quantity": entry.quantity,
            "set_code": printing.set_code if printing else None,
            "printing_id": entry.printing_id, "card": candidate_view(best), "foil": entry.foil,
            "source": {"location_id": source.location_id, "printing_id": source.printing_id, "foil": source.foil}
            if source else None}


def _recognise_slots(session, embedder, frame, scan: SheetScan, names: NameCheck | None) -> tuple[
        str | None, list[Recognition], list[np.ndarray | None], list[np.ndarray | None], list[np.ndarray | None]]:
    """
    The recognition of every slot in view: on a scan sheet one per slot (empty slots and slots in
    motion without candidates, settled slots from their last search, the rest searched in one
    batch); without a sheet the single card held up, or nothing while a sheet seen moments ago is
    out of sight. Returns the sheet's template name (None without a sheet), the fingerprints of the
    slots searched in this frame, of every occupied slot, and of the slots in motion as well.
    """
    sheet = find_sheet(frame)
    if sheet is None:
        if scan.sheet_recent:
            return None, [], [], [], []
        return None, [recognise_free(session, embedder, frame, names)], [None], [None], [None]
    name = sheet.template.name
    recognitions: list[Recognition | None] = []
    prints: list[np.ndarray | None] = []
    current: list[np.ndarray | None] = []
    moving: list[np.ndarray | None] = []
    searched = []
    for index, slot in enumerate(sheet.slots):
        print_ = fingerprint(slot.image) if slot.occupied else None
        current.append(print_)
        in_motion = print_ is not None and scan.moving(name, index, print_)
        moving.append(print_ if in_motion else None)
        if print_ is None or in_motion:
            recognitions.append(Recognition(corners=slot.corners, candidates=[], margin=0.0))
            prints.append(None)
            continue
        settled = scan.settled(name, index, print_)
        if settled is not None:
            recognitions.append(replace(settled, corners=slot.corners))
            prints.append(None)
        else:
            recognitions.append(None)
            prints.append(print_)
            searched.append((index, slot))
    found = recognise_images(session, embedder, [(slot.image, slot.corners) for _, slot in searched], names, frame)
    for (index, _), recognition in zip(searched, found):
        recognitions[index] = recognition
    return name, recognitions, prints, current, moving


def scan_frame(user_id: int, location_id: int | None, deck_id: int | None, data: bytes, embedder,
                scan: SheetScan, booking: Booking, names: NameCheck | None = None, check_id: int | None = None) -> dict:
    """
    Recognises one frame, feeds the per-slot trackers and, for each accepted card, books one copy:
    of its most similar printing when keeping printings or for a basic land, else without a
    printing, so reprints of a card share one entry. Into the collection at the location, or, with
    a deck, onto its main board and to its location, taken from the stock if wanted (see
    `scan_into_deck`). A database conflict, such as a deadlock with an undo of the same card,
    rolls the frame back and is reported; such an error names the slots whose cards were decided
    before it (`decided`), which then count as seen. With a running deck check (`check_id`) nothing is booked:
    each accepted card counts one copy for the check instead (`ticked`). Returns the message for
    the scan page.
    """
    frame = decode_image(data)
    if frame is None:
        return {"type": "error", "detail": "recognition.unreadable"}
    scan.decided_slots = []
    try:
        return _scan_recognised(user_id, location_id, deck_id, frame, embedder, scan, booking, names, check_id)
    except (CollectionRejected, DeckRejected, CheckRejected) as rejected:
        return {"type": "error", "detail": str(rejected), "decided": list(scan.decided_slots)}
    except OperationalError:
        return {"type": "error", "detail": "collection.conflict", "decided": list(scan.decided_slots)}


def _scan_recognised(user_id: int, location_id: int | None, deck_id: int | None, frame, embedder,
                     scan: SheetScan, booking: Booking, names: NameCheck | None, check_id: int | None = None) -> dict:
    """
    The body of `scan_frame` in one transaction: a rejected add rolls back every add of the frame,
    and the capture images written for it are removed again.
    """
    written: list[Path] = []
    try:
        return _scan_in_transaction(user_id, location_id, deck_id, frame, embedder, scan, booking, names, written,
                                    check_id)
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise


def _scan_in_transaction(user_id: int, location_id: int | None, deck_id: int | None, frame, embedder,
                         scan: SheetScan, booking: Booking, names: NameCheck | None, written: list[Path],
                         check_id: int | None = None) -> dict:
    with SessionFactory.begin() as session:
        check = running_check(session, user_id, check_id) if check_id is not None else None
        if check is not None:
            deck_id = check.deck_id
        template, recognitions, prints, current, moving = _recognise_slots(session, embedder, frame, scan, names)
        views, decisions = scan.observe(template, recognitions, prints, current, moving)
        added, reviews, ticked = [], [], []
        for decision in decisions:
            seen = views[decision.slot].recognition
            if decision.event == ScanEvent.ACCEPTED and check is not None:
                best = decision.candidates[0]
                line = tick(session, check, best.oracle_id, best.printing_id)
                _keep(session, user_id, seen, CHECKED, embedder.name, template, decision.slot, written, frame,
                      deck_id=deck_id, printing_id=best.printing_id)
                ticked.append({"slot": decision.slot, "card": candidate_view(best), "scanned": line.scanned,
                               "check_id": check.id})
            elif decision.event == ScanEvent.ACCEPTED:
                best = decision.candidates[0]
                printing_id = best.printing_id if booking.keep_printing or best.basic_land else None
                booked = _book(session, user_id, location_id, deck_id, best, printing_id, booking) | {"slot": decision.slot}
                capture = _keep(session, user_id, seen, COUNTED, embedder.name, template, decision.slot, written, frame,
                                entry_id=booked["entry_id"],
                                deck_id=deck_id, foil=booked["foil"], printing_id=booked["printing_id"])
                added.append(booked | {"capture_id": capture.id if capture else None,
                                       "collector_lines": list(seen.collector_lines)})
            else:
                capture = _keep(session, user_id, seen, OPEN, embedder.name, template, decision.slot, written, frame,
                                deck_id=deck_id)
                reviews.append({"slot": decision.slot, "review_id": capture.id if capture else str(uuid.uuid4()),
                                "capture_id": capture.id if capture else None,
                                "candidates": [candidate_view(candidate) for candidate in decision.candidates]})
        return {
            "type": "frame",
            "width": frame.shape[1],
            "height": frame.shape[0],
            "template": template,
            "slots": [{"corners": view.recognition.corners, "status": view.status.value,
                       "best": candidate_view(view.recognition.candidates[0]) if view.recognition.candidates else None,
                       "details": details(view.recognition)}
                      for view in views],
            "added": added,
            "ticked": ticked,
            "reviews": reviews,
        }


def setup_frame(data: bytes) -> dict:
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
    one, and no slots while a sheet seen moments ago is out of sight), each slot's outline, best card and status (empty, moving, seen, counted, review; a single slot
    without a sheet), the cards just added to the collection at the session's location (`added`)
    and the cards to choose by hand (`reviews`), each naming its slot; or why a frame could not be
    handled (`error`). The location is the query parameter
    `location` (an id; missing for none). Cards are booked without a printing unless
    `printing=keep` (basic lands always keep theirs). With `deck` (an id) cards go into that deck
    and to its location instead, taken from the stock unless `stock=add`; each `added` item then
    names where its copy came from (`source`, for undoing).
    With `check` (the id of a running deck check) nothing is booked; each counted card counts for the
    check (`ticked`, with how many copies of it are scanned now). A text message
    `{"printing": "keep" | "none", "stock": "take" | "add", "foil": "yes" | "no"}` switches these (and
    whether cards are booked as foil) mid-scan without losing
    which cards were counted. With `mode=setup` nothing is scanned: each frame of an
    empty scan sheet is answered with the camera setup checks (`setup`). The session must be signed in and the page served from
    this host or an allowed origin; each frame checks the session again, so a sign-out or
    deactivation ends the scan. Any other text message ends it as well.
    """
    if not trusted_origin(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return
    try:
        location_id = query_id(websocket.query_params.get("location"))
        deck_id = query_id(websocket.query_params.get("deck"))
        check_id = query_id(websocket.query_params.get("check"))
    except ValueError:
        await websocket.close(code=POLICY_VIOLATION)
        return
    user_id = await run_in_threadpool(_allowed_user_id, websocket, location_id, deck_id, check_id)
    if user_id is None:
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    setup = websocket.query_params.get("mode") == "setup"
    booking = Booking(keep_printing=websocket.query_params.get("printing") == "keep",
                      from_stock=websocket.query_params.get("stock") != "add")
    scan_state = SheetScan(settings.recognition_min_margin)
    embedder = websocket.app.state.embedder
    names = name_check(websocket.app.state)
    try:
        while True:
            message = await websocket.receive()
            arrived_at = asyncio.get_running_loop().time()
            if message["type"] == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data is None:
                if not apply_settings(message.get("text"), booking):
                    await websocket.close(code=POLICY_VIOLATION)
                    return
                continue
            if len(data) > MAX_IMAGE_BYTES:
                await websocket.close(code=TOO_BIG)
                return
            if await run_in_threadpool(signed_in_user_id, websocket) != user_id:
                await websocket.close(code=POLICY_VIOLATION)
                return
            if setup:
                await websocket.send_json(await run_in_threadpool(setup_frame, data))
            else:
                answer = await run_in_threadpool(scan_frame, user_id, location_id, deck_id, data, embedder, scan_state,
                                                 booking, names, check_id)
                await websocket.send_json(observed(user_id, answer, scan_state, data, arrived_at))
    except WebSocketDisconnect:
        return
