import asyncio
import json
import secrets
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import delete, select

from db.engine import SessionFactory
from db.collection import Location
from db.deck_checks import DeckCheck
from db.decks import Deck
from db.pairings import StoredPairing
from db.users import AppUser
from recognition.scan import SheetScan
from services.collection import CollectionRejected, own_location
from services.deck_checks import CheckRejected, running_check
from services.decks import DeckRejected, own_deck
from services.sessions import resolve_session_hash, session_hash
from web.auth import COOKIE, CurrentUser
from web.recognition import MAX_IMAGE_BYTES, name_check
from web.scan import (POLICY_VIOLATION, TOO_BIG, Booking, apply_settings, observed, query_id, scan_frame,
                      signed_in_user_id, trusted_origin)
from web.settings import settings

router = APIRouter(tags=["scan"])

PAIRING_MINUTES = 10
PHONE_GRACE_HOURS = 12
LEAVE = {"type": "leave"}
WATCH_QUEUE = 100
PHONE_INBOX = 1000
PEER_LENGTH = 32
CLOSED = {"type": "closed"}


class Mailbox:
    """
    A bounded queue that its reader's event loop owns; anyone, from any thread or loop, can post
    to it. A post is handed over through that loop, so the reader always wakes up. When full, the
    oldest message goes.
    """

    def __init__(self, size: int):
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=size)
        self._loop = asyncio.get_running_loop()

    def post(self, message: dict) -> None:
        """Hands the message to the reader; a mailbox whose reader's loop has ended swallows it."""
        try:
            self._loop.call_soon_threadsafe(self._put, message)
        except RuntimeError:
            return

    def _put(self, message: dict) -> None:
        if self._queue.full():
            self._queue.get_nowait()
        self._queue.put_nowait(message)

    async def get(self) -> dict:
        return await self._queue.get()


@dataclass
class Pairing:
    """
    A phone paired with a signed-in page: the phone sends camera frames for the user, the page
    (one or more watching sockets) sees every answer and sets where and how cards are booked. For
    the live picture both sides pass WebRTC messages through it: each watching page has a `peer`
    id; its messages reach the phone marked with that id (`phone_inbox`), and the phone's answers
    reach only the page they name, so several pages can each hold their own picture.
    """

    token: str
    user_id: int
    username: str
    expires_at: datetime
    location_id: int | None = None
    deck_id: int | None = None
    check_id: int | None = None
    booking: Booking = field(default_factory=Booking)
    watchers: set[Mailbox] = field(default_factory=set)
    peers: dict[str, Mailbox] = field(default_factory=dict)
    phone_inbox: Mailbox | None = None
    session_hash: str | None = None
    phone_connected: bool = False
    phone_seen: bool = False
    phone_left_at: datetime | None = None
    closed: bool = False

    def publish(self, message: dict) -> None:
        """Hands a message to every watching page; a page that falls WATCH_QUEUE messages behind loses the oldest."""
        for mailbox in list(self.watchers):
            mailbox.post(message)

    def to_page(self, peer: str, message: dict) -> None:
        """Hands a message to the one watching page with this peer id, if it still watches."""
        mailbox = self.peers.get(peer)
        if mailbox is not None:
            mailbox.post(message)

    def to_phone(self, message: dict) -> None:
        """Hands a message to the phone; one that falls PHONE_INBOX messages behind loses the oldest."""
        if self.phone_inbox is not None:
            self.phone_inbox.post(message)

    def close(self) -> None:
        """Ends the pairing; the phone's socket ends with its next frame, watching pages are told."""
        self.closed = True
        self.publish(CLOSED)


class Pairings:
    """
    The pairings of this backend process: stored in `scan_pairing`, so they outlast a restart, and
    held in memory with their live connections once used. A pairing is good for PAIRING_MINUTES
    until the phone first connects. From then on it lasts while the phone stays, whether a page
    watches or not, so the page can be left and opened again. It ends when the phone page says
    goodbye (closed), when the page unpairs, or once the phone has been gone PHONE_GRACE_HOURS
    without a goodbye (a locked phone, a lost connection or a restart comes back within that).
    Meanwhile the token stays the permission: whoever holds it can connect as the returning phone.
    A stored pairing that comes back after a restart counts its phone as gone since then.
    """

    def __init__(self):
        self._by_token: dict[str, Pairing] = {}
        self._lock = threading.Lock()

    def create(self, user_id: int, username: str) -> Pairing:
        """A new pairing for the user, with a random 128-bit token, stored at once."""
        self._drop_stale()
        pairing = Pairing(token=secrets.token_urlsafe(16), user_id=user_id, username=username,
                          expires_at=datetime.now(UTC) + timedelta(minutes=PAIRING_MINUTES))
        with SessionFactory.begin() as session:
            session.add(StoredPairing(token=pairing.token, user_id=user_id, created_at=datetime.now(UTC),
                                      expires_at=pairing.expires_at, phone_seen=False, keep_printing=False,
                                      from_stock=True, foil=False))
        with self._lock:
            self._by_token[pairing.token] = pairing
        return pairing

    def find(self, token: str | None) -> Pairing | None:
        """The pairing of the token while it is good, from memory or from storage, else None."""
        self._drop_stale()
        if not token:
            return None
        with self._lock:
            known = self._by_token.get(token)
            if known is not None:
                return known
            with SessionFactory() as session:
                stored = session.get(StoredPairing, token)
                pairing = _restored(session, stored) if stored is not None else None
                left_unrecorded = stored is not None and stored.phone_seen and stored.phone_left_at is None
            if pairing is None or _stale(pairing, datetime.now(UTC)):
                return None
            if left_unrecorded:
                self.save(pairing)
            self._by_token[token] = pairing
            return pairing

    def current(self, user_id: int) -> Pairing | None:
        """The user's newest pairing that is still good, if any."""
        self._drop_stale()
        with SessionFactory() as session:
            tokens = session.scalars(select(StoredPairing.token).where(StoredPairing.user_id == user_id)
                                     .order_by(StoredPairing.created_at.desc())).all()
        return next((pairing for pairing in map(self.find, tokens) if pairing is not None), None)

    def save(self, pairing: Pairing) -> None:
        """
        Stores what may change of a pairing: its phone, target, booking settings and the watching
        page's session. A target deleted meanwhile (a location, a deck, a discarded check) is
        stored as none, while the pairing in memory keeps it, so the phone's frames are refused
        rather than booked somewhere else.
        """
        with SessionFactory.begin() as session:
            stored = session.get(StoredPairing, pairing.token)
            if stored is None:
                return
            stored.phone_seen, stored.phone_left_at = pairing.phone_seen, pairing.phone_left_at
            stored.location_id = _existing(session, Location, pairing.location_id)
            stored.deck_id = _existing(session, Deck, pairing.deck_id)
            stored.check_id = _existing(session, DeckCheck, pairing.check_id)
            stored.keep_printing, stored.from_stock = pairing.booking.keep_printing, pairing.booking.from_stock
            stored.foil, stored.session_hash = pairing.booking.foil, pairing.session_hash

    def forget(self) -> None:
        """Forgets the pairings held in memory, as a restart does; the stored ones load again when used."""
        with self._lock:
            self._by_token.clear()

    def end(self, pairing: Pairing) -> None:
        """Closes the pairing and deletes it."""
        pairing.close()
        with self._lock:
            self._by_token.pop(pairing.token, None)
        with SessionFactory.begin() as session:
            session.execute(delete(StoredPairing).where(StoredPairing.token == pairing.token))

    def _drop_stale(self) -> None:
        now = datetime.now(UTC)
        with self._lock:
            stale = [pairing for pairing in self._by_token.values() if _stale(pairing, now)]
        for pairing in stale:
            self.end(pairing)
        with SessionFactory.begin() as session:
            session.execute(delete(StoredPairing).where(
                (~StoredPairing.phone_seen & (StoredPairing.expires_at < now))
                | (StoredPairing.phone_left_at < now - timedelta(hours=PHONE_GRACE_HOURS))))


def _existing(session, model, row_id: int | None) -> int | None:
    """The id if a row of the model has it, else None."""
    return row_id if row_id is not None and session.get(model, row_id) is not None else None


def _stale(pairing: Pairing, now: datetime) -> bool:
    """Whether a pairing has ended: closed, its code unused past expiry, or its phone gone past the grace time."""
    unused = not pairing.phone_seen and now > pairing.expires_at
    gone = (not pairing.phone_connected and pairing.phone_left_at is not None
            and now - pairing.phone_left_at > timedelta(hours=PHONE_GRACE_HOURS))
    return pairing.closed or unused or gone


def _restored(session, stored: StoredPairing) -> Pairing | None:
    """
    A stored pairing back in memory, without connections; a phone it had counts as gone since now,
    if not before (the server stopped while it was connected), and `find` stores that time.
    """
    user = session.get(AppUser, stored.user_id)
    if user is None:
        return None
    left_at = stored.phone_left_at or (datetime.now(UTC) if stored.phone_seen else None)
    return Pairing(token=stored.token, user_id=stored.user_id, username=user.username, expires_at=stored.expires_at,
                   location_id=stored.location_id, deck_id=stored.deck_id, check_id=stored.check_id,
                   booking=Booking(keep_printing=stored.keep_printing, from_stock=stored.from_stock, foil=stored.foil),
                   session_hash=stored.session_hash, phone_seen=stored.phone_seen, phone_left_at=left_at)


PAIRINGS = Pairings()


class PairingView(BaseModel):
    """A pairing: its token, how long it waits for a first phone, whether a phone is connected, and the ICE servers for the live picture."""

    token: str
    expires_at: datetime
    ice_servers: list[dict]
    phone_connected: bool = False


@router.post("/scan/pairings", status_code=201)
def create_pairing(user: CurrentUser) -> PairingView:
    """Starts pairing a phone with the signed-in user; the phone opens the page `/handy/<token>`."""
    pairing = PAIRINGS.create(user.id, user.username)
    return PairingView(token=pairing.token, expires_at=pairing.expires_at, ice_servers=settings.ice_servers)


@router.get("/scan/pairings/current")
def current_pairing(user: CurrentUser) -> PairingView:
    """The user's pairing that is still going, so a page opened again can watch it; 404 without one."""
    pairing = PAIRINGS.current(user.id)
    if pairing is None:
        raise HTTPException(status_code=404, detail="pairing.notFound")
    return PairingView(token=pairing.token, expires_at=pairing.expires_at, ice_servers=settings.ice_servers,
                       phone_connected=pairing.phone_connected)


@router.delete("/scan/pairings/{token}", status_code=204)
def end_pairing(token: str, user: CurrentUser) -> None:
    """Ends one of the user's pairings; the phone stops scanning."""
    pairing = PAIRINGS.find(token)
    if pairing is None or pairing.user_id != user.id:
        raise HTTPException(status_code=404, detail="pairing.notFound")
    PAIRINGS.end(pairing)


def _target_allowed(user_id: int, location_id: int | None, deck_id: int | None, check_id: int | None = None) -> bool:
    try:
        with SessionFactory() as session:
            own_location(session, user_id, location_id)
            if deck_id is not None:
                own_deck(session, user_id, deck_id)
            if check_id is not None:
                running_check(session, user_id, check_id)
    except (CollectionRejected, DeckRejected, CheckRejected):
        return False
    return True


def _still_signed_in(pairing: Pairing) -> bool:
    """
    Whether the page that watches the pairing is still signed in as its user (an active user with a
    live session). Checking it keeps that session alive while the phone scans, as the page's own
    requests would.
    """
    with SessionFactory.begin() as session:
        user = resolve_session_hash(session, pairing.session_hash)
        return user is not None and user.id == pairing.user_id


async def _apply_watch_message(pairing: Pairing, text: str | None, peer: str) -> bool:
    """
    Applies a page's message to the pairing: booking settings as on the scan socket, a target
    `{"target": {"location": id | null, "deck": id | null, "check": id | null}}` of the user's own
    (a running deck check counts cards instead of booking them), or a WebRTC message
    for the phone (see `rtc_message`), which goes on marked with the page's `peer` id; False for
    anything else.
    """
    try:
        message = json.loads(text or "")
    except ValueError:
        return False
    signal = rtc_message(message, len((text or "").encode()))
    if signal is not None:
        if pairing.phone_connected:
            pairing.to_phone(signal | {"peer": peer})
        return True
    if isinstance(message, dict) and set(message) == {"target"} and isinstance(message["target"], dict):
        try:
            location_id = query_id(_as_text(message["target"].get("location")))
            deck_id = query_id(_as_text(message["target"].get("deck")))
            check_id = query_id(_as_text(message["target"].get("check")))
        except ValueError:
            return False
        if not await run_in_threadpool(_target_allowed, pairing.user_id, location_id, deck_id, check_id):
            return False
        pairing.location_id, pairing.deck_id, pairing.check_id = location_id, deck_id, check_id
        await run_in_threadpool(PAIRINGS.save, pairing)
        return True
    if not apply_settings(text, pairing.booking):
        return False
    await run_in_threadpool(PAIRINGS.save, pairing)
    return True


RTC_KINDS = ("offer", "answer", "candidate", "bye")
RTC_LIMIT = 16 * 1024


def rtc_message(message, size: int) -> dict | None:
    """
    A WebRTC message passed between phone and page for the live picture, rebuilt from its known
    fields only: `{"type": "rtc", "kind": offer | answer | candidate | bye}` with an `sdp` text for
    offers and answers or a `candidate` (`candidate`, `sdpMid`, `sdpMLineIndex`) for candidates,
    at most RTC_LIMIT bytes, and the `peer` it is for or from, a short text, if it names one. None
    for anything else.
    """
    if size > RTC_LIMIT or not isinstance(message, dict) or message.get("type") != "rtc":
        return None
    peer = message.get("peer")
    if peer is not None and (not isinstance(peer, str) or not 0 < len(peer) <= PEER_LENGTH):
        return None
    kind = message.get("kind")
    if kind not in RTC_KINDS:
        return None
    signal: dict = {"type": "rtc", "kind": kind}
    if kind in ("offer", "answer"):
        if not isinstance(message.get("sdp"), str):
            return None
        signal["sdp"] = message["sdp"]
    if kind == "candidate":
        candidate = message.get("candidate")
        if not isinstance(candidate, dict) or not isinstance(candidate.get("candidate"), str):
            return None
        mid, index = candidate.get("sdpMid"), candidate.get("sdpMLineIndex")
        if (mid is not None and not isinstance(mid, str)) or (index is not None and (not isinstance(index, int) or isinstance(index, bool))):
            return None
        signal["candidate"] = {"candidate": candidate["candidate"], "sdpMid": mid, "sdpMLineIndex": index}
    if peer is not None:
        signal["peer"] = peer
    return signal


def _as_text(value) -> str | None:
    return None if value is None else str(value)


@router.websocket("/scan/watch")
async def watch_pairing(websocket: WebSocket) -> None:
    """
    The signed-in page's side of a pairing (`pairing` query parameter, the user's own): gets
    `{"type": "phone", "connected": bool}` when the phone comes or goes, every answer the phone
    gets, and `{"type": "closed"}` when the pairing ends; sends booking settings and the target as
    text messages. Closing it leaves the pairing going, so the page can watch it again later.
    """
    if not trusted_origin(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return
    pairing = await run_in_threadpool(PAIRINGS.find, websocket.query_params.get("pairing"))
    user_id = await run_in_threadpool(signed_in_user_id, websocket)
    if pairing is None or user_id != pairing.user_id:
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    cookie = websocket.cookies.get(COOKIE)
    pairing.session_hash = session_hash(cookie) if cookie else None
    queue = Mailbox(WATCH_QUEUE)
    peer = secrets.token_urlsafe(9)
    pairing.watchers.add(queue)
    pairing.peers[peer] = queue
    await run_in_threadpool(PAIRINGS.save, pairing)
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
                if not await _apply_watch_message(pairing, received.get("text"), peer):
                    await websocket.close(code=POLICY_VIOLATION)
                    return
                receiving = asyncio.create_task(websocket.receive())
    except WebSocketDisconnect:
        return
    finally:
        receiving.cancel()
        forwarding.cancel()
        pairing.watchers.discard(queue)
        pairing.peers.pop(peer, None)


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
        "added": len(answer["added"]) + len(answer.get("ticked", [])), "reviews": len(answer["reviews"]),
    }


@router.websocket("/scan/phone")
async def phone_scan(websocket: WebSocket) -> None:
    """
    The phone's side of a pairing: no sign-in, the `pairing` token is the permission, and only to
    send camera frames for its user, while a page watches and no other phone is connected. The
    first message is `{"type": "paired", "user": name}`, then one answer per frame (`for_phone`),
    booked where the page has set it; the page gets the full answers. The `paired` message also
    holds the ICE servers for the live picture, whose WebRTC messages pass both ways as text
    (`rtc_message`; the phone's must name the `peer` page they are for); any other text message from
    the phone ends the socket, as do the end of the pairing and a page session that no longer holds (signed out,
    expired, user deactivated).
    """
    if not trusted_origin(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return
    pairing = await run_in_threadpool(PAIRINGS.find, websocket.query_params.get("pairing"))
    if pairing is None or pairing.phone_connected or (not pairing.phone_seen and not pairing.watchers):
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    pairing.phone_connected = True
    pairing.phone_seen = True
    pairing.phone_left_at = None
    await run_in_threadpool(PAIRINGS.save, pairing)
    pairing.publish({"type": "phone", "connected": True})
    await websocket.send_json({"type": "paired", "user": pairing.username, "ice_servers": settings.ice_servers})
    scan_state = SheetScan(settings.recognition_min_margin)
    embedder = websocket.app.state.embedder
    names = name_check(websocket.app.state)
    receiving = asyncio.create_task(websocket.receive())
    inbox = Mailbox(PHONE_INBOX)
    pairing.phone_inbox = inbox
    forwarding = asyncio.create_task(inbox.get())
    try:
        while True:
            done, _ = await asyncio.wait({receiving, forwarding}, return_when=asyncio.FIRST_COMPLETED)
            if forwarding in done:
                await websocket.send_json(forwarding.result())
                forwarding = asyncio.create_task(inbox.get())
            if receiving not in done:
                continue
            message = receiving.result()
            arrived_at = asyncio.get_running_loop().time()
            receiving = asyncio.create_task(websocket.receive())
            if message["type"] == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data is None:
                text = message.get("text") or ""
                try:
                    parsed = json.loads(text)
                except ValueError:
                    parsed = None
                if parsed == LEAVE:
                    await run_in_threadpool(PAIRINGS.end, pairing)
                    await websocket.close()
                    return
                signal = rtc_message(parsed, len(text.encode()))
                if signal is None or "peer" not in signal:
                    await websocket.close(code=POLICY_VIOLATION)
                    return
                pairing.to_page(signal.pop("peer"), signal)
                continue
            if len(data) > MAX_IMAGE_BYTES:
                await websocket.close(code=TOO_BIG)
                return
            if pairing.closed or not await run_in_threadpool(_still_signed_in, pairing):
                await websocket.send_json(CLOSED)
                await websocket.close(code=POLICY_VIOLATION)
                return
            answer = await run_in_threadpool(scan_frame, pairing.user_id, pairing.location_id, pairing.deck_id, data,
                                             embedder, scan_state, pairing.booking, names, pairing.check_id)
            observed(pairing.user_id, answer, scan_state, data, arrived_at)
            await websocket.send_json(for_phone(answer))
            pairing.publish(answer)
    except (WebSocketDisconnect, RuntimeError):
        return
    finally:
        receiving.cancel()
        forwarding.cancel()
        if pairing.phone_inbox is inbox:
            pairing.phone_inbox = None
        if not pairing.closed:
            pairing.phone_connected = False
            pairing.phone_left_at = datetime.now(UTC)
            PAIRINGS.save(pairing)
            pairing.publish({"type": "phone", "connected": False})
