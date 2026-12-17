import asyncio
import json
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from db.engine import SessionFactory
from recognition.scan import SheetScan
from services.collection import CollectionRejected, own_location
from services.decks import DeckRejected, own_deck
from services.sessions import resolve_session
from web.auth import COOKIE, CurrentUser
from web.recognition import MAX_IMAGE_BYTES, name_check
from web.scan import (POLICY_VIOLATION, TOO_BIG, Booking, apply_settings, query_id, scan_frame, signed_in_user_id,
                      trusted_origin)
from web.settings import settings

router = APIRouter(tags=["scan"])

PAIRING_MINUTES = 10
WATCH_QUEUE = 100
CLOSED = {"type": "closed"}


@dataclass
class Pairing:
    """
    A phone paired with a signed-in page: the phone sends camera frames for the user, the page
    (one or more watching sockets) sees every answer and sets where and how cards are booked.
    """

    token: str
    user_id: int
    username: str
    expires_at: datetime
    location_id: int | None = None
    deck_id: int | None = None
    booking: Booking = field(default_factory=Booking)
    watchers: set[asyncio.Queue] = field(default_factory=set)
    session_token: str | None = None
    phone_connected: bool = False
    phone_seen: bool = False
    closed: bool = False

    def publish(self, message: dict) -> None:
        """Hands a message to every watching page; a page that falls WATCH_QUEUE messages behind loses the oldest."""
        for queue in self.watchers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(message)

    def close(self) -> None:
        """Ends the pairing; the phone's socket ends with its next frame, watching pages are told."""
        self.closed = True
        self.publish(CLOSED)


class Pairings:
    """
    The pairings of this backend process, in memory. A pairing is good for PAIRING_MINUTES until
    the phone first connects, and from then on as long as a page watches it.
    """

    def __init__(self):
        self._by_token: dict[str, Pairing] = {}

    def create(self, user_id: int, username: str) -> Pairing:
        """A new pairing for the user, with a random 128-bit token."""
        self._drop_stale()
        pairing = Pairing(token=secrets.token_urlsafe(16), user_id=user_id, username=username,
                          expires_at=datetime.now(UTC) + timedelta(minutes=PAIRING_MINUTES))
        self._by_token[pairing.token] = pairing
        return pairing

    def find(self, token: str | None) -> Pairing | None:
        """The pairing of the token while it is good, else None."""
        self._drop_stale()
        return self._by_token.get(token or "")

    def end(self, pairing: Pairing) -> None:
        """Closes the pairing and forgets it."""
        pairing.close()
        self._by_token.pop(pairing.token, None)

    def _drop_stale(self) -> None:
        now = datetime.now(UTC)
        for token, pairing in list(self._by_token.items()):
            unused = not pairing.phone_seen and now > pairing.expires_at
            orphaned = pairing.phone_connected and not pairing.watchers
            if pairing.closed or unused or orphaned:
                self.end(pairing)


PAIRINGS = Pairings()


class PairingView(BaseModel):
    token: str
    expires_at: datetime


@router.post("/scan/pairings", status_code=201)
def create_pairing(user: CurrentUser) -> PairingView:
    """Starts pairing a phone with the signed-in user; the phone opens the page `/handy/<token>`."""
    pairing = PAIRINGS.create(user.id, user.username)
    return PairingView(token=pairing.token, expires_at=pairing.expires_at)


@router.delete("/scan/pairings/{token}", status_code=204)
def end_pairing(token: str, user: CurrentUser) -> None:
    """Ends one of the user's pairings; the phone stops scanning."""
    pairing = PAIRINGS.find(token)
    if pairing is None or pairing.user_id != user.id:
        raise HTTPException(status_code=404, detail="pairing.notFound")
    PAIRINGS.end(pairing)


def _target_allowed(user_id: int, location_id: int | None, deck_id: int | None) -> bool:
    try:
        with SessionFactory() as session:
            own_location(session, user_id, location_id)
            if deck_id is not None:
                own_deck(session, user_id, deck_id)
    except (CollectionRejected, DeckRejected):
        return False
    return True


def _still_signed_in(pairing: Pairing) -> bool:
    """
    Whether the page that watches the pairing is still signed in as its user (an active user with a
    live session). Checking it keeps that session alive while the phone scans, as the page's own
    requests would.
    """
    with SessionFactory.begin() as session:
        user = resolve_session(session, pairing.session_token)
        return user is not None and user.id == pairing.user_id


async def _apply_watch_message(pairing: Pairing, text: str | None) -> bool:
    """
    Applies a page's message to the pairing: booking settings as on the scan socket, or a target
    `{"target": {"location": id | null, "deck": id | null}}` of the user's own; False for anything else.
    """
    try:
        message = json.loads(text or "")
    except ValueError:
        return False
    if isinstance(message, dict) and set(message) == {"target"} and isinstance(message["target"], dict):
        try:
            location_id = query_id(_as_text(message["target"].get("location")))
            deck_id = query_id(_as_text(message["target"].get("deck")))
        except ValueError:
            return False
        if not await run_in_threadpool(_target_allowed, pairing.user_id, location_id, deck_id):
            return False
        pairing.location_id, pairing.deck_id = location_id, deck_id
        return True
    return apply_settings(text, pairing.booking)


def _as_text(value) -> str | None:
    return None if value is None else str(value)


@router.websocket("/scan/watch")
async def watch_pairing(websocket: WebSocket) -> None:
    """
    The signed-in page's side of a pairing (`pairing` query parameter, the user's own): gets
    `{"type": "phone", "connected": bool}` when the phone comes or goes, every answer the phone
    gets, and `{"type": "closed"}` when the pairing ends; sends booking settings and the target as
    text messages. Closing it ends the pairing.
    """
    if not trusted_origin(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return
    pairing = PAIRINGS.find(websocket.query_params.get("pairing"))
    user_id = await run_in_threadpool(signed_in_user_id, websocket)
    if pairing is None or user_id != pairing.user_id:
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    pairing.session_token = websocket.cookies.get(COOKIE)
    queue: asyncio.Queue = asyncio.Queue(maxsize=WATCH_QUEUE)
    pairing.watchers.add(queue)
    await websocket.send_json({"type": "phone", "connected": pairing.phone_connected})
    receiving = asyncio.create_task(websocket.receive())
    forwarding = asyncio.create_task(queue.get())
    try:
        while True:
            done, _ = await asyncio.wait({receiving, forwarding}, return_when=asyncio.FIRST_COMPLETED)
            if forwarding in done:
                message = forwarding.result()
                await websocket.send_json(message)
                if message is CLOSED:
                    await websocket.close()
                    return
                forwarding = asyncio.create_task(queue.get())
            if receiving in done:
                received = receiving.result()
                if received["type"] == "websocket.disconnect":
                    return
                if not await _apply_watch_message(pairing, received.get("text")):
                    await websocket.close(code=POLICY_VIOLATION)
                    return
                receiving = asyncio.create_task(websocket.receive())
    except WebSocketDisconnect:
        return
    finally:
        receiving.cancel()
        forwarding.cancel()
        pairing.watchers.discard(queue)
        if not pairing.watchers:
            PAIRINGS.end(pairing)


def for_phone(answer: dict) -> dict:
    """
    What the phone gets of an answer: slot outlines and states with the shown card names, and how
    many cards were added or went to review; collection details (entries, quantities, where copies
    came from) stay with the page.
    """
    if answer.get("type") != "frame":
        return answer
    return {
        "type": "frame", "width": answer["width"], "height": answer["height"], "template": answer["template"],
        "slots": [{"corners": slot["corners"], "status": slot["status"],
                   "name": (slot["best"] or {}).get("printed_name") or (slot["best"] or {}).get("name")}
                  for slot in answer["slots"]],
        "added": len(answer["added"]), "reviews": len(answer["reviews"]),
    }


@router.websocket("/scan/phone")
async def phone_scan(websocket: WebSocket) -> None:
    """
    The phone's side of a pairing: no sign-in, the `pairing` token is the permission, and only to
    send camera frames for its user, while a page watches and no other phone is connected. The
    first message is `{"type": "paired", "user": name}`, then one answer per frame (`for_phone`),
    booked where the page has set it; the page gets the full answers. The socket ends when the
    pairing ends or the page's session no longer holds (signed out, expired, user deactivated); any
    text message from the phone ends it as well.
    """
    if not trusted_origin(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return
    pairing = PAIRINGS.find(websocket.query_params.get("pairing"))
    if pairing is None or pairing.phone_connected or not pairing.watchers:
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    pairing.phone_connected = True
    pairing.phone_seen = True
    pairing.publish({"type": "phone", "connected": True})
    await websocket.send_json({"type": "paired", "user": pairing.username})
    scan_state = SheetScan(settings.recognition_min_margin)
    embedder = websocket.app.state.embedder
    names = name_check(websocket.app.state)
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
            if pairing.closed or not await run_in_threadpool(_still_signed_in, pairing):
                await websocket.send_json(CLOSED)
                await websocket.close(code=POLICY_VIOLATION)
                return
            answer = await run_in_threadpool(scan_frame, pairing.user_id, pairing.location_id, pairing.deck_id, data,
                                             embedder, scan_state, pairing.booking, names)
            await websocket.send_json(for_phone(answer))
            pairing.publish(answer)
    except WebSocketDisconnect:
        return
    finally:
        if not pairing.closed:
            pairing.phone_connected = False
            pairing.publish({"type": "phone", "connected": False})
