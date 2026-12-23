import asyncio
import hashlib
import json
import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from db.engine import SessionFactory
from db.sorters import Sorter
from recognition.scan import SheetScan
from services.foil_check import check_foil, finish_known
from services.sort_plans import Placement, PlanRejected, apply_placement, own_plan, plan_bin_for
from services.sorting import BINS, SortedCard, bin_place, choose_bin
from web.auth import CurrentUser
from web.scan import FRAME_OBSERVERS, POLICY_VIOLATION, signed_in_user_id, trusted_origin
from web.settings import settings

router = APIRouter(tags=["sorter"])
logger = logging.getLogger(__name__)

PAIRING_MINUTES = 10
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,128}")
FEEDER_TEMPLATE = "feeder"
FIELD_SLOT = 0
UNREADABLE = "recognition.unreadable"
CARD_REFUSALS = ("collection.quantity", "collection.printing", "card.notFound", "deck.quantity", "deck.format", "deck.board")
COMMAND_SECONDS = {"home": 40.0, "route": 10.0, "feed": 10.0, "tilt": 5.0, "jog": 20.0}
DEFAULT_COMMAND_SECONDS = 5.0
SETTLE_SECONDS = 0.6
EMPTY_FRAMES = 4
NO_FRAME_SECONDS = 10.0
DECISION_SECONDS = 20.0
HISTORY = 50
WATCH_QUEUE = 100
OBSERVATION_QUEUE = 200
SCAN_HANDOVER_SECONDS = 2.0
GLOSS_SETTLE_SECONDS = 0.25
GLOSS_WAIT_SECONDS = 2.0
FRAME_POLL_SECONDS = 0.05
CODE_TEXT = 32
CALIBRATION_FIELDS = ("feedStroke", "feedHandover", "tiltAngle", "tiltCentre")
JOG_AXES = ("feed", "field", "sled")
JOG_LIMIT_MM = 200.0


def token_hash(token: str) -> str:
    """The SHA-256 hash a sorter's device token is stored under."""
    return hashlib.sha256(token.encode()).hexdigest()


class DeviceError(Exception):
    """A command the sorter refused or could not finish, with its error code (`busy`, `home_failed`, `offline`, `timeout`, …)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class DeviceLink:
    """
    The open connection of one sorter: commands go out with a `seq` of their own and wait for the
    answer that repeats it, so answers find their command whatever order they come in. `hello`
    holds what the sorter last reported of itself; `homed` follows its answers.
    """

    def __init__(self, websocket: WebSocket, sorter_id: int, user_id: int):
        self.websocket = websocket
        self.sorter_id = sorter_id
        self.user_id = user_id
        self.hello: dict = {}
        self._seq = 0
        self._pending: dict[int, asyncio.Future] = {}

    async def command(self, kind: str, **fields) -> dict:
        """Sends a command and returns the sorter's answer; raises DeviceError on an error answer, a timeout or a lost link."""
        self._seq += 1
        seq = self._seq
        future = asyncio.get_running_loop().create_future()
        self._pending[seq] = future
        try:
            await self.websocket.send_text(json.dumps({"seq": seq, "type": kind, **fields}))
            answer = await asyncio.wait_for(future, COMMAND_SECONDS.get(kind, DEFAULT_COMMAND_SECONDS))
        except TimeoutError as timeout:
            raise DeviceError("timeout") from timeout
        except (WebSocketDisconnect, RuntimeError) as lost:
            raise DeviceError("offline") from lost
        finally:
            self._pending.pop(seq, None)
        if answer.get("type") == "error":
            raise DeviceError(str(answer.get("code") or "error")[:CODE_TEXT])
        return answer

    def answered(self, message: dict) -> None:
        """Hands an answer to the command waiting for its `seq`; answers nobody waits for any more are dropped."""
        if message.get("type") == "homed":
            self.hello["homed"] = True
        elif message.get("type") == "error" and message.get("code") == "not_homed":
            self.hello["homed"] = False
        future = self._pending.get(message.get("seq"))
        if future is not None and not future.done():
            future.set_result(message)

    def lost(self) -> None:
        """Fails every command still waiting, as the link is gone."""
        for future in self._pending.values():
            if not future.done():
                future.set_exception(DeviceError("offline"))
        self._pending.clear()


@dataclass
class Observation:
    """What one frame of the user's scan showed in the sorter's field: its status, and the decision it brought, if any."""

    status: str
    decided: SortedCard | None
    problem: str | None = None


@dataclass
class SortSession:
    """
    A run of the sorter for its user. Its task drives the machine card by card from the frames the
    user's scan socket (the computer's camera or a paired phone) recognises:
    1. home the sled and feed the first card into the field;
    2. wait for the scan's decision on the field's slot: counted, or sent to review;
    3. settle whether a counted card is foil (card data, collector line, then the gloss light:
       `_check_foil`), choose the card's bin by the session's plan and move the sled there (`route`);
    4. feed: the card falls into its bin, the next one comes into the field. Frames from before the
       feed are dropped at once; if no decision came within SETTLE_SECONDS after it, the old card
       still counts as lying there, so the slot is released and the next card counts even if it is
       the same card;
    5. once the card lies in its bin, book what the bin does: a card counted into the collection
       moves to the bin's location, a card sorted for a deck check counts for it. The history keeps
       the entry that holds the copy afterwards (`entry_id`, `location_id`), for undoing it there;
    6. go on with 2.
    A card the scan recognised but could not book (no copy in stock, a refused deck) goes to the
    review bin with its problem. A pause takes effect after the card in hand: nothing is routed or
    fed until the session is resumed, and the waiting does not run into a timeout meanwhile.
    `phase` shows where the cycle stands (homing, feeding, waiting for a decision, routing).
    The field staying empty for EMPTY_FRAMES frames is fed once more; empty again, the stack is done.
    No frames for NO_FRAME_SECONDS, or no decision for DECISION_SECONDS, pause the run with a reason
    (`no_frames`, `jam`), which the user resumes after looking. A refused or failed command, or the
    sorter's link going away, ends it with the device's error code.

    The session follows one scan at a time: frames of another scan are ignored while the followed one
    sent a frame within SCAN_HANDOVER_SECONDS; after that the other takes over, as when the scan page
    is reopened or the phone takes over from the computer's camera.
    """

    user_id: int
    sorter_id: int
    link: DeviceLink
    plan_id: int | None = None
    state: str = "starting"
    phase: str = "homing"
    reason: str | None = None
    counts: list[int] = field(default_factory=lambda: [0] * BINS)
    history: list[dict] = field(default_factory=list)
    observations: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=OBSERVATION_QUEUE))
    resumed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    scan: SheetScan | None = None
    decided_since_feed: bool = False
    scan_seen_at: float = 0.0
    frame: bytes | None = None
    held_scan: SheetScan | None = None
    unhold_after: float | None = None
    frame_at: float = 0.0
    reader: object | None = None
    foil: dict | None = None
    ending: tuple[str, str | None] = ("stopped", None)

    def view(self) -> dict:
        """The session as the scan page shows it."""
        return {"type": "session", "sorter_id": self.sorter_id, "plan_id": self.plan_id, "state": self.state,
                "phase": self.phase,
                "reason": self.reason, "counts": list(self.counts),
                "last": self.history[-1] if self.history else None}

    def observe(self, observation: Observation, scan: SheetScan) -> None:
        """Takes a frame of the scan it follows; a full queue loses its oldest frame."""
        now = asyncio.get_running_loop().time()
        if self.scan is not None and scan is not self.scan and now - self.scan_seen_at < SCAN_HANDOVER_SECONDS:
            return
        self.scan, self.scan_seen_at = scan, now
        if observation.decided is not None:
            self.decided_since_feed = True
        if self.observations.full():
            self.observations.get_nowait()
        self.observations.put_nowait(observation)

    def end(self, state: str, reason: str | None = None) -> None:
        """Ends the run from outside: its task stops and the session closes with this state."""
        self.ending = (state, reason)
        if self.task is not None:
            self.task.cancel()


class SorterHub:
    """
    The sorters of this backend process: their open links, pending pairing codes, running sessions
    and the scan pages watching them. Everything lives in this one process and is only touched on
    its event loop, as the phone pairings are.
    """

    def __init__(self):
        self.links: dict[int, DeviceLink] = {}
        self.codes: dict[str, tuple[int, datetime]] = {}
        self.sessions: dict[int, SortSession] = {}
        self.watchers: dict[int, set[asyncio.Queue]] = {}

    def _drop_expired_codes(self) -> None:
        now = datetime.now(UTC)
        for code in [code for code, (_, expires_at) in self.codes.items() if expires_at <= now]:
            del self.codes[code]

    def create_code(self, user_id: int) -> tuple[str, datetime]:
        """A new pairing code for the user, good for PAIRING_MINUTES."""
        self._drop_expired_codes()
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        expires_at = datetime.now(UTC) + timedelta(minutes=PAIRING_MINUTES)
        self.codes[code] = (user_id, expires_at)
        return code, expires_at

    def take_code(self, code: str) -> int | None:
        """The user a pairing code is for, while it is good; a code works once."""
        self._drop_expired_codes()
        entry = self.codes.pop(code.strip().upper(), None)
        return entry[0] if entry is not None else None

    def publish(self, user_id: int, message: dict) -> None:
        """Hands a message to every scan page of the user watching the sorter; a page far behind loses the oldest."""
        for queue in list(self.watchers.get(user_id, ())):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(message)

    def unwatch(self, user_id: int, queue: asyncio.Queue) -> None:
        queues = self.watchers.get(user_id)
        if queues is not None:
            queues.discard(queue)
            if not queues:
                del self.watchers[user_id]

    def end_sessions_of(self, sorter_id: int, reason: str) -> None:
        """Ends the session running on a sorter, as its link is gone or it was removed."""
        for session in list(self.sessions.values()):
            if session.sorter_id == sorter_id:
                session.end("error", reason)

    def observe(self, user_id: int, answer: dict, scan: SheetScan, data: bytes = b"", arrived_at: float | None = None) -> None:
        """
        Passes a frame of the user's scan to their running session, if it shows the sorter's field:
        its status and the decision on the field's slot. A frame whose booking of the field's card was
        refused for that card (CARD_REFUSALS: no copy in stock, not allowed in the deck) counts as that
        card sent to review with the refusal as its problem; any other error (a deck check finished
        elsewhere, the target deleted) would refuse every card alike, so it pauses the session with it
        as the reason, and a card it decided unbooked is released so it is decided again after the
        resume; an unreadable frame is no frame.
        """
        session = self.sessions.get(user_id)
        if session is None:
            return
        if answer.get("type") == "error":
            detail = str(answer.get("detail") or "")[:CODE_TEXT]
            if not detail or detail == UNREADABLE or session.phase != "waiting":
                return
            if detail in CARD_REFUSALS and FIELD_SLOT in (answer.get("decided") or ()):
                session.observe(Observation("review", SortedCard(review=True, card=None, problem=detail)), scan)
            else:
                if FIELD_SLOT in (answer.get("decided") or ()):
                    scan.release(FIELD_SLOT)
                session.observe(Observation("error", None, problem=detail), scan)
            return
        if answer.get("type") != "frame" or answer.get("template") != FEEDER_TEMPLATE:
            return
        slots = answer.get("slots") or []
        status = slots[FIELD_SLOT]["status"] if len(slots) > FIELD_SLOT else "empty"
        decided = None
        for item in answer.get("added", ()):
            if item.get("slot") == FIELD_SLOT:
                decided = SortedCard(review=False, card=item.get("card"), entry_id=item.get("entry_id"),
                                     deck_id=item.get("deck_id"), printing_id=item.get("printing_id"),
                                     foil=bool(item.get("foil")), capture_id=item.get("capture_id"),
                                     collector_lines=tuple(item.get("collector_lines") or ()))
        for item in answer.get("ticked", ()):
            if item.get("slot") == FIELD_SLOT:
                decided = SortedCard(review=False, card=item.get("card"), printing_id=(item.get("card") or {}).get("printing_id"),
                                     ticked_check_id=item.get("check_id"))
        for item in answer.get("reviews", ()):
            if item.get("slot") == FIELD_SLOT:
                decided = SortedCard(review=True, card=None)
        if data and (session.scan is None or scan is session.scan):
            session.frame = data
            session.frame_at = arrived_at if arrived_at is not None else asyncio.get_running_loop().time()
            if session.unhold_after is not None and session.frame_at >= session.unhold_after and session.held_scan is scan:
                _let_go(session, scan)
        session.observe(Observation(status, decided), scan)


SORTERS = SorterHub()
FRAME_OBSERVERS.append(SORTERS.observe)


def _drain(session: SortSession) -> None:
    while not session.observations.empty():
        session.observations.get_nowait()


def _phase(session: SortSession, phase: str) -> None:
    """Moves the session to its next phase; watching pages see it."""
    session.phase = phase
    SORTERS.publish(session.user_id, session.view())


async def _feed(session: SortSession) -> None:
    """
    One feed stroke. The frames from before it are dropped once it is done; if no decision came
    during the settling time, the old card's decision still holds the slot, so it is released.
    """
    _phase(session, "feeding")
    await session.link.command("feed")
    _drain(session)
    session.decided_since_feed = False
    _phase(session, "waiting")
    await asyncio.sleep(SETTLE_SECONDS)
    if not session.decided_since_feed and session.scan is not None:
        session.scan.release(FIELD_SLOT)


async def _next_card(session: SortSession) -> SortedCard | str:
    """
    The decision on the card in the field, or `empty` when the field stays empty, `no_frames`, `jam`,
    or the scan's error that keeps it from deciding. While the session is paused neither timeout runs: they start afresh once it is resumed.
    """
    loop = asyncio.get_running_loop()
    empty = 0
    deadline = loop.time() + DECISION_SECONDS
    while True:
        remaining = deadline - loop.time()
        try:
            observation = await asyncio.wait_for(session.observations.get(), max(0.0, min(remaining, NO_FRAME_SECONDS)))
        except TimeoutError:
            if not session.resumed.is_set():
                await session.resumed.wait()
                deadline = loop.time() + DECISION_SECONDS
                continue
            return "jam" if loop.time() >= deadline else "no_frames"
        if observation.decided is not None:
            return observation.decided
        if observation.problem is not None:
            return observation.problem
        empty = empty + 1 if observation.status == "empty" else 0
        if empty >= EMPTY_FRAMES:
            return "empty"


async def _route(session: SortSession, row: int, column: int) -> None:
    """
    Moves the sled to the bin; a sorter that lost its homing meanwhile (its drivers switched off
    during a long pause) is homed first.
    """
    _phase(session, "routing")
    try:
        await session.link.command("route", row=row, column=column)
    except DeviceError as failed:
        if failed.code != "not_homed":
            raise
        await session.link.command("home")
        await session.link.command("route", row=row, column=column)


def _decide(user_id: int, plan_id: int | None, card: SortedCard) -> tuple[Placement, str | None]:
    """The card's bin by the session's plan; the default bins, with the reason, if the plan cannot be read."""
    try:
        with SessionFactory() as session:
            return plan_bin_for(session, user_id, plan_id, card), None
    except (SQLAlchemyError, ValueError):
        return Placement(choose_bin(card)), "plan.unreadable"


def _apply(user_id: int, placement: Placement, card: SortedCard) -> tuple[dict, str | None]:
    """What sorting the card into its bin books, once it lies there; nothing, with the reason, if that fails."""
    try:
        with SessionFactory.begin() as session:
            placed = apply_placement(session, user_id, placement, card)
            return {"entry_id": placed.entry_id, "location_id": placed.location_id, "check_id": placed.check_id}, None
    except (SQLAlchemyError, ValueError):
        return {"entry_id": card.entry_id, "location_id": None, "check_id": None}, "booking.failed"


async def _gloss_frame(session: SortSession) -> bytes | None:
    """
    A frame of the field with the gloss light on. The scan holds the field's slot meanwhile, so the
    lit card is neither counted again nor taken as gone; the light goes on, the first frame that
    arrived GLOSS_SETTLE_SECONDS after that is taken, and the light goes off again whatever happens,
    a refused command or a stop included. The slot is let go by `SorterHub.observe` once a frame
    that arrived GLOSS_SETTLE_SECONDS after the light went off has been seen, which the scan still
    handled as held; so the first frame it counts with again is an unlit one. Should no frame come,
    it is let go after GLOSS_WAIT_SECONDS more. None when no lit frame arrives within GLOSS_WAIT_SECONDS.
    """
    loop = asyncio.get_running_loop()
    scan = session.scan
    if scan is not None:
        scan.hold(FIELD_SLOT)
    try:
        await session.link.command("gloss", on=True)
        lit_at = loop.time() + GLOSS_SETTLE_SECONDS
        while loop.time() < lit_at + GLOSS_WAIT_SECONDS:
            if session.frame_at >= lit_at and session.frame is not None:
                return session.frame
            await asyncio.sleep(FRAME_POLL_SECONDS)
        return None
    finally:
        try:
            await session.link.command("gloss", on=False)
        except DeviceError:
            logger.warning("Switching the gloss light of sorter %s off failed", session.sorter_id)
        if scan is not None:
            session.held_scan, session.unhold_after = scan, loop.time() + GLOSS_SETTLE_SECONDS
            loop.call_later(GLOSS_SETTLE_SECONDS + GLOSS_WAIT_SECONDS, _let_go, session, scan)


def _let_go(session: SortSession, scan: SheetScan) -> None:
    """Lets the field's slot go, if it is still held for this scan."""
    if session.held_scan is scan:
        scan.unhold(FIELD_SLOT)
        session.held_scan, session.unhold_after = None, None


def _foil(user_id: int, card: SortedCard, plain: bytes | None, glossed: bytes | None, reader) -> tuple[SortedCard, dict]:
    """
    Settles the card's finish and rebooks a copy booked in the wrong one; the card as it was, with
    no verdict, if anything in that fails (logged): the check is a help, and sorting goes on without it.
    """
    try:
        with SessionFactory.begin() as session:
            booked, verdict = check_foil(session, user_id, card, plain, glossed, reader,
                                         settings.captures_dir if settings.captures_enabled else None)
            return booked, {"foil": verdict.foil, "source": verdict.source}
    except Exception:
        logger.exception("The foil check of a sorted card failed")
        return card, {"foil": None, "source": None}


def _needs_gloss(card: SortedCard) -> bool:
    try:
        with SessionFactory() as session:
            return not finish_known(session, card)
    except SQLAlchemyError:
        return False


async def _check_foil(session: SortSession, card: SortedCard) -> SortedCard:
    """
    Settles whether a counted card is foil before it is routed, so the plan's foil and price rules
    see its real finish: from the card data where its printing has one finish only, else from the
    collector line and the gloss light. A card to review is left alone.
    """
    if card.review:
        return card
    plain = session.frame
    glossed = None
    if await run_in_threadpool(_needs_gloss, card):
        try:
            glossed = await _gloss_frame(session)
        except DeviceError as failed:
            logger.warning("The gloss light of sorter %s failed: %s", session.sorter_id, failed.code)
    booked, verdict = await run_in_threadpool(_foil, session.user_id, card, plain, glossed, session.reader)
    session.foil = verdict
    return booked


def _set(session: SortSession, state: str, reason: str | None = None) -> None:
    session.state, session.reason = state, reason
    SORTERS.publish(session.user_id, session.view())


async def _run(session: SortSession) -> None:
    """The session's task: drives the sorter until the stack is done, the user stops it or the sorter fails."""
    try:
        await session.link.command("home")
        session.resumed.set()
        _set(session, "running")
        await _feed(session)
        refed = False
        while True:
            await session.resumed.wait()
            result = await _next_card(session)
            if result == "empty":
                if refed:
                    _set(session, "finished", "empty")
                    return
                refed = True
                await session.resumed.wait()
                await _feed(session)
                continue
            if isinstance(result, str):
                session.resumed.clear()
                _set(session, "paused", result)
                continue
            refed = False
            await session.resumed.wait()
            result = await _check_foil(session, result)
            placement, unread = await run_in_threadpool(_decide, session.user_id, session.plan_id, result)
            row, column = bin_place(placement.bin)
            await _route(session, row, column)
            await _feed(session)
            placed, failed = await run_in_threadpool(_apply, session.user_id, placement, result)
            session.counts[placement.bin] += 1
            session.history = [*session.history, {"seq": sum(session.counts), "bin": placement.bin, "review": result.review,
                                                  "card": result.card, "deck_id": result.deck_id,
                                                  "foil": None if result.review else result.foil,
                                                  "foil_source": (session.foil or {}).get("source"),
                                                  "problem": result.problem or unread or failed, **placed}][-HISTORY:]
            session.foil = None
            SORTERS.publish(session.user_id, session.view())
    except DeviceError as failed:
        _set(session, "error", failed.code)
    except asyncio.CancelledError:
        _set(session, *session.ending)
        raise
    except Exception:
        logger.exception("The sorting session of user %s failed", session.user_id)
        _set(session, "error", "internal")
    finally:
        if SORTERS.sessions.get(session.user_id) is session:
            SORTERS.sessions.pop(session.user_id, None)


def _sorter_view(sorter: Sorter) -> dict:
    link = SORTERS.links.get(sorter.id)
    return {"id": sorter.id, "name": sorter.name, "online": link is not None, "firmware": sorter.firmware,
            "last_seen_at": sorter.last_seen_at.isoformat() if sorter.last_seen_at else None,
            "homed": bool(link and link.hello.get("homed"))}


def _own_sorter(user_id: int, sorter_id: int) -> Sorter:
    with SessionFactory() as session:
        sorter = session.get(Sorter, sorter_id)
        if sorter is None or sorter.user_id != user_id:
            raise HTTPException(status_code=404, detail="sorter.notFound")
        session.expunge(sorter)
        return sorter


def _sorters(user_id: int) -> list[dict]:
    with SessionFactory() as session:
        return [_sorter_view(sorter) for sorter in session.scalars(
            select(Sorter).where(Sorter.user_id == user_id).order_by(Sorter.created_at))]


class SorterPairingView(BaseModel):
    code: str
    expires_at: datetime


class SorterRename(BaseModel):
    name: str = Field(max_length=80)

    @field_validator("name")
    @classmethod
    def not_blank(cls, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("sorter.nameEmpty")
        return name


class SorterCommand(BaseModel):
    """A command for a sorter from the setup page: its `type` and the fields that type takes."""

    type: str
    row: int | None = None
    column: int | None = None
    axis: str | None = None
    mm: float | None = None
    on: bool | None = None
    brightness: int | None = Field(default=None, ge=0, le=255)
    feedStroke: float | None = Field(default=None, gt=0, lt=100)
    feedHandover: float | None = Field(default=None, gt=0, lt=100)
    tiltAngle: float | None = Field(default=None, gt=0, le=60)
    tiltCentre: float | None = Field(default=None, ge=30, le=150)
    columns: list[float] | None = Field(default=None, min_length=3, max_length=3)


def device_fields(command: SorterCommand) -> dict:
    """The fields the sorter gets for a command, checked for its type; raises a 422 for anything it does not take."""
    def bad() -> HTTPException:
        return HTTPException(status_code=422, detail="sorter.badCommand")

    if command.type in ("home", "feed", "stop", "status"):
        return {}
    if command.type == "route":
        if command.row not in (0, 1) or command.column not in (0, 1, 2):
            raise bad()
        return {"row": command.row, "column": command.column}
    if command.type == "tilt":
        if command.row not in (0, 1):
            raise bad()
        return {"row": command.row}
    if command.type == "jog":
        if command.axis not in JOG_AXES or command.mm is None or abs(command.mm) > JOG_LIMIT_MM:
            raise bad()
        return {"axis": command.axis, "mm": command.mm}
    if command.type == "light":
        return {"on": bool(command.on), "brightness": command.brightness if command.brightness is not None else 255}
    if command.type == "gloss":
        return {"on": bool(command.on)}
    if command.type == "calibrate":
        fields = {name: getattr(command, name) for name in CALIBRATION_FIELDS if getattr(command, name) is not None}
        if command.columns is not None:
            if any(not 0 <= distance <= 165 for distance in command.columns):
                raise bad()
            fields["columns"] = command.columns
        return fields
    raise bad()


@router.post("/sorters/pairings", status_code=201)
async def create_sorter_pairing(user: CurrentUser) -> SorterPairingView:
    """Starts pairing a sorter: its setup page takes this code, good for PAIRING_MINUTES and once."""
    code, expires_at = SORTERS.create_code(user.id)
    return SorterPairingView(code=code, expires_at=expires_at)


@router.get("/sorters")
def list_sorters(user: CurrentUser) -> list[dict]:
    """
    The user's sorters, whether each is connected and homed, and its firmware. A sorter's `name` is
    empty until the user names it; the page shows a numbered default then.
    """
    return _sorters(user.id)


def _rename(user_id: int, sorter_id: int, name: str) -> dict:
    _own_sorter(user_id, sorter_id)
    with SessionFactory.begin() as session:
        sorter = session.get(Sorter, sorter_id)
        if sorter is None:
            raise HTTPException(status_code=404, detail="sorter.notFound")
        sorter.name = name
        return _sorter_view(sorter)


@router.patch("/sorters/{sorter_id}")
async def rename_sorter(sorter_id: int, rename: SorterRename, user: CurrentUser) -> dict:
    """Renames one of the user's sorters; watching pages see the new name."""
    view = await run_in_threadpool(_rename, user.id, sorter_id, rename.name)
    SORTERS.publish(user.id, {"type": "sorters"})
    return view


@router.delete("/sorters/{sorter_id}", status_code=204)
async def remove_sorter(sorter_id: int, user: CurrentUser) -> None:
    """Removes one of the user's sorters; a connected one forgets its pairing and returns to its setup, a running session ends."""
    await run_in_threadpool(_own_sorter, user.id, sorter_id)
    SORTERS.end_sessions_of(sorter_id, "removed")

    def delete() -> None:
        with SessionFactory.begin() as session:
            sorter = session.get(Sorter, sorter_id)
            if sorter is not None:
                session.delete(sorter)

    await run_in_threadpool(delete)
    link = SORTERS.links.get(sorter_id)
    if link is not None:
        try:
            await link.websocket.send_text(json.dumps({"type": "unpaired"}))
            await link.websocket.close()
        except (WebSocketDisconnect, RuntimeError):
            pass
    SORTERS.publish(user.id, {"type": "sorters"})


@router.post("/sorters/{sorter_id}/commands")
async def command_sorter(sorter_id: int, command: SorterCommand, user: CurrentUser) -> dict:
    """
    Sends one command to a connected sorter, for setting it up and testing it, and returns its
    answer. While a session runs on it, only `stop` and `status` go through.
    """
    await run_in_threadpool(_own_sorter, user.id, sorter_id)
    fields = device_fields(command)
    link = SORTERS.links.get(sorter_id)
    if link is None:
        raise HTTPException(status_code=409, detail="sorter.offline")
    session = SORTERS.sessions.get(user.id)
    if session is not None and session.sorter_id == sorter_id and command.type not in ("stop", "status"):
        raise HTTPException(status_code=409, detail="sorter.sessionRunning")
    try:
        return await link.command(command.type, **fields)
    except DeviceError as failed:
        raise HTTPException(status_code=409, detail=f"sorter.device.{failed.code}") from failed


class SessionStart(BaseModel):
    sorter_id: int
    plan_id: int | None = None


def _own_plan(user_id: int, plan_id: int) -> None:
    try:
        with SessionFactory() as session:
            own_plan(session, user_id, plan_id)
    except PlanRejected as rejected:
        raise HTTPException(status_code=404, detail=str(rejected)) from rejected


@router.post("/sorter/session", status_code=201)
async def start_session(start: SessionStart, user: CurrentUser, request: Request) -> dict:
    """
    Starts sorting with one of the user's connected sorters, by one of the user's bin plans (without
    one, cards to review go into bin 0 and all others into the last); the scan page must be
    scanning the sorter's field.
    """
    await run_in_threadpool(_own_sorter, user.id, start.sorter_id)
    if start.plan_id is not None:
        await run_in_threadpool(_own_plan, user.id, start.plan_id)
    if user.id in SORTERS.sessions:
        raise HTTPException(status_code=409, detail="sorter.sessionRunning")
    link = SORTERS.links.get(start.sorter_id)
    if link is None:
        raise HTTPException(status_code=409, detail="sorter.offline")
    session = SortSession(user_id=user.id, sorter_id=start.sorter_id, link=link, plan_id=start.plan_id,
                          reader=getattr(request.app.state, "name_reader", None))
    SORTERS.sessions[user.id] = session
    session.task = asyncio.create_task(_run(session))
    SORTERS.publish(user.id, session.view())
    return session.view()


def _current(user_id: int) -> SortSession:
    session = SORTERS.sessions.get(user_id)
    if session is None:
        raise HTTPException(status_code=404, detail="sorter.noSession")
    return session


@router.get("/sorter/session")
async def session_state(user: CurrentUser) -> dict:
    """The user's running session; 404 without one."""
    return _current(user.id).view()


@router.post("/sorter/session/pause")
async def pause_session(user: CurrentUser) -> dict:
    """Pauses the session after the card in hand: nothing more is routed or fed until it is resumed."""
    session = _current(user.id)
    session.resumed.clear()
    _set(session, "paused", "user")
    return session.view()


@router.post("/sorter/session/resume")
async def resume_session(user: CurrentUser) -> dict:
    """Resumes a paused session; after a jam or missing frames it waits for the card in the field again."""
    session = _current(user.id)
    if session.state == "paused":
        session.resumed.set()
        _set(session, "running")
    return session.view()


@router.post("/sorter/session/stop")
async def stop_session(user: CurrentUser) -> dict:
    """Stops the session and the sorter at once."""
    session = _current(user.id)
    session.end("stopped")
    try:
        await session.link.command("stop")
    except DeviceError:
        pass
    if SORTERS.sessions.get(user.id) is session:
        SORTERS.sessions.pop(user.id, None)
    return session.view() | {"state": "stopped"}


@router.websocket("/sorter/watch")
async def watch_sorters(websocket: WebSocket) -> None:
    """
    The scan page's view of the user's sorters: first `{"type": "sorters", "sorters": [...]}` and
    the running session, then every change of either. Nothing is sent to it.
    """
    if not trusted_origin(websocket):
        await websocket.close(code=POLICY_VIOLATION)
        return
    user_id = await run_in_threadpool(signed_in_user_id, websocket)
    if user_id is None:
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=WATCH_QUEUE)
    SORTERS.watchers.setdefault(user_id, set()).add(queue)
    await websocket.send_json({"type": "sorters", "sorters": await run_in_threadpool(_sorters, user_id)})
    session = SORTERS.sessions.get(user_id)
    if session is not None:
        await websocket.send_json(session.view())
    receiving = asyncio.create_task(websocket.receive())
    forwarding = asyncio.create_task(queue.get())
    try:
        while True:
            done, _ = await asyncio.wait({receiving, forwarding}, return_when=asyncio.FIRST_COMPLETED)
            if receiving in done:
                return
            message = forwarding.result()
            if message.get("type") == "sorters":
                message = {"type": "sorters", "sorters": await run_in_threadpool(_sorters, user_id)}
            await websocket.send_json(message)
            forwarding = asyncio.create_task(queue.get())
    except (WebSocketDisconnect, RuntimeError):
        return
    finally:
        receiving.cancel()
        forwarding.cancel()
        SORTERS.unwatch(user_id, queue)


def _authorised(token: str | None) -> Sorter | None:
    if not token:
        return None
    with SessionFactory() as session:
        sorter = session.scalars(select(Sorter).where(Sorter.token_hash == token_hash(token))).first()
        if sorter is not None:
            session.expunge(sorter)
        return sorter


def _pair(user_id: int) -> tuple[Sorter, str]:
    token = secrets.token_urlsafe(32)
    with SessionFactory.begin() as session:
        sorter = Sorter(user_id=user_id, name="", token_hash=token_hash(token), created_at=datetime.now(UTC))
        session.add(sorter)
        session.flush()
        session.expunge(sorter)
    return sorter, token


def _seen(sorter_id: int, hello: dict) -> None:
    with SessionFactory.begin() as session:
        sorter = session.get(Sorter, sorter_id)
        if sorter is None:
            return
        sorter.last_seen_at = datetime.now(UTC)
        sorter.device = str(hello.get("device") or "")[:32] or sorter.device
        sorter.firmware = str(hello.get("firmware") or "")[:32] or sorter.firmware


async def _refuse(websocket: WebSocket, unpaired: bool) -> None:
    """Turns a device away: one with a token of a removed sorter learns it is unpaired and returns to its setup."""
    if not unpaired:
        await websocket.close(code=POLICY_VIOLATION)
        return
    await websocket.accept()
    await websocket.send_json({"type": "unpaired"})
    await websocket.close()


@router.websocket("/sorter/device")
async def sorter_device(websocket: WebSocket) -> None:
    """
    A sorter's own connection. With `Authorization: Bearer <token>` it is the paired sorter of that
    token; a well-formed token of no sorter (one removed while offline) gets `unpaired`, which sends
    the device back to its setup. With `X-Pairing-Code` (a code from POST /sorters/pairings) a new
    sorter is paired for the code's user; it gets `{"type": "paired", "token": …}` and then reconnects
    with its token. The sorter sends `hello` (device id, firmware, `homed`, `drivers`), answers, each
    with the `seq` of its command, and a `status` without `seq` when it switched its drivers off for
    idling. A second connection of the same sorter replaces the first; a session running on the
    sorter ends when its link goes away, with `offline`.
    """
    authorization = websocket.headers.get("authorization") or ""
    token = authorization.removeprefix("Bearer ").strip() if authorization.startswith("Bearer ") else None
    sorter = await run_in_threadpool(_authorised, token)
    if sorter is None:
        if token is not None:
            await _refuse(websocket, unpaired=TOKEN_PATTERN.fullmatch(token) is not None)
            return
        user_id = SORTERS.take_code(websocket.headers.get("x-pairing-code") or "")
        if user_id is None:
            await _refuse(websocket, unpaired=False)
            return
        sorter, token = await run_in_threadpool(_pair, user_id)
        await websocket.accept()
        await websocket.send_json({"type": "paired", "token": token})
        SORTERS.publish(user_id, {"type": "sorters"})
        await websocket.close()
        return
    await websocket.accept()
    link = DeviceLink(websocket, sorter.id, sorter.user_id)
    previous = SORTERS.links.get(sorter.id)
    SORTERS.links[sorter.id] = link
    if previous is not None:
        previous.lost()
        SORTERS.end_sessions_of(sorter.id, "offline")
        try:
            await previous.websocket.close()
        except (WebSocketDisconnect, RuntimeError):
            pass
    SORTERS.publish(sorter.user_id, {"type": "sorters"})
    try:
        while True:
            text = await websocket.receive_text()
            try:
                message = json.loads(text)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            kind = message.get("type")
            if kind == "hello":
                link.hello = message
                await run_in_threadpool(_seen, sorter.id, message)
                SORTERS.publish(sorter.user_id, {"type": "sorters"})
            elif kind == "error" and not message.get("seq"):
                SORTERS.publish(sorter.user_id, {"type": "sorter_error", "sorter_id": sorter.id,
                                                 "code": str(message.get("code") or "error")[:CODE_TEXT]})
            elif "seq" in message:
                link.answered(message)
                if kind == "homed" or message.get("code") == "not_homed":
                    SORTERS.publish(sorter.user_id, {"type": "sorters"})
            elif kind == "status":
                link.hello = link.hello | {"homed": bool(message.get("homed")), "drivers": message.get("drivers")}
                SORTERS.publish(sorter.user_id, {"type": "sorters"})
    except (WebSocketDisconnect, RuntimeError):
        return
    finally:
        link.lost()
        if SORTERS.links.get(sorter.id) is link:
            SORTERS.links.pop(sorter.id, None)
            SORTERS.end_sessions_of(sorter.id, "offline")
            SORTERS.publish(sorter.user_id, {"type": "sorters"})
