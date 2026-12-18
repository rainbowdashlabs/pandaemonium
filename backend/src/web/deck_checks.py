from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from db.deck_checks import DeckCheck
from services.captures import CaptureRejected, label_capture
from services.collection import CollectionRejected
from services.deck_checks import (CheckRejected, CheckResult, accept, check_result, deck_checks, discard_check,
                                  finish_check, own_check, running_check, start_check, take_in, take_out, tick, untick)
from services.decks import DeckRejected
from services.ids import as_uuid
from web.auth import CurrentUser, DatabaseSession
from web.cards import CardSummary, parse_uuid

router = APIRouter(tags=["deck checks"])


class CheckStart(BaseModel):
    """Whether the sideboard counts too; commander and main board always do."""

    include_side: bool = False


class CheckLineView(BaseModel):
    """One card of a check: copies on the list, scanned, and how the two differ."""

    card: CardSummary
    boards: list[str]
    expected: int
    scanned: int
    missing: int
    extra: int
    accepted: bool


class CheckView(BaseModel):
    """A check with its progress (copies ticked of those on the list) and every card it covers."""

    id: int
    deck_id: int
    started_at: datetime
    finished_at: datetime | None
    include_side: bool
    expected: int
    ticked: int
    missing: int
    extra: int
    lines: list[CheckLineView]


class CheckSummary(BaseModel):
    """A check in the deck's history; `missing` and `extra` are set once it is finished."""

    id: int
    started_at: datetime
    finished_at: datetime | None
    missing: int | None
    extra: int | None


class Tick(BaseModel):
    """A copy counted by hand, such as a card picked in the review list (`capture_id` labels its scan)."""

    oracle_id: str = Field(max_length=40)
    printing_id: str | None = Field(default=None, max_length=40)
    capture_id: str | None = Field(default=None, max_length=40)


class Accepted(BaseModel):
    accepted: bool


def _view(result: CheckResult) -> CheckView:
    check = result.check
    return CheckView(
        id=check.id, deck_id=check.deck_id, started_at=check.started_at, finished_at=check.finished_at,
        include_side=check.include_side, expected=result.expected, ticked=result.ticked, missing=result.missing,
        extra=result.extra,
        lines=[CheckLineView(card=CardSummary.of(line.card), boards=list(line.boards), expected=line.expected,
                             scanned=line.scanned, missing=line.missing, extra=line.extra, accepted=line.accepted)
               for line in result.lines])


def _summary(check: DeckCheck) -> CheckSummary:
    return CheckSummary(id=check.id, started_at=check.started_at, finished_at=check.finished_at,
                        missing=check.missing, extra=check.extra)


def _rejected(rejected: ValueError) -> HTTPException:
    detail = str(rejected)
    return HTTPException(status_code=404 if detail.endswith("notFound") else 409, detail=detail)


@router.post("/decks/{deck_id}/checks", status_code=201)
def start_deck_check(deck_id: int, start: CheckStart, user: CurrentUser, session: DatabaseSession) -> CheckView:
    """Starts checking the deck, or takes up its check that is still running."""
    try:
        check = start_check(session, user.id, deck_id, start.include_side)
    except DeckRejected as rejected:
        raise _rejected(rejected)
    return _view(check_result(session, check))


@router.get("/decks/{deck_id}/checks")
def list_deck_checks(deck_id: int, user: CurrentUser, session: DatabaseSession) -> list[CheckSummary]:
    """The deck's checks, newest first."""
    try:
        return [_summary(check) for check in deck_checks(session, user.id, deck_id)]
    except DeckRejected as rejected:
        raise _rejected(rejected)


@router.get("/checks/{check_id}")
def get_check(check_id: int, user: CurrentUser, session: DatabaseSession) -> CheckView:
    """One check with its cards."""
    try:
        return _view(check_result(session, own_check(session, user.id, check_id)))
    except CheckRejected as rejected:
        raise _rejected(rejected)


@router.post("/checks/{check_id}/ticks")
def tick_card(check_id: int, counted: Tick, user: CurrentUser, session: DatabaseSession) -> CheckView:
    """Counts one copy by hand, such as a card picked in the review list, whose scan it labels."""
    try:
        check = running_check(session, user.id, check_id)
        oracle_id = parse_uuid(counted.oracle_id)
        printing_id = as_uuid(counted.printing_id) if counted.printing_id else None
        tick(session, check, oracle_id, printing_id)
        if counted.capture_id:
            label_capture(session, user.id, counted.capture_id, oracle_id, printing_id=printing_id,
                          deck_id=check.deck_id, checked=True)
    except (CheckRejected, CaptureRejected) as rejected:
        raise _rejected(rejected)
    return _view(check_result(session, check))


@router.delete("/checks/{check_id}/ticks/{oracle_id}")
def untick_card(check_id: int, oracle_id: str, user: CurrentUser, session: DatabaseSession) -> CheckView:
    """Takes back one counted copy of the card."""
    try:
        check = running_check(session, user.id, check_id)
        untick(session, check, parse_uuid(oracle_id))
    except CheckRejected as rejected:
        raise _rejected(rejected)
    return _view(check_result(session, check))


@router.put("/checks/{check_id}/lines/{oracle_id}/accepted")
def accept_line(check_id: int, oracle_id: str, change: Accepted, user: CurrentUser,
                session: DatabaseSession) -> CheckView:
    """Leaves the card's difference to the list as it is („stimmt so“), or takes that back."""
    try:
        check = own_check(session, user.id, check_id)
        accept(session, check, parse_uuid(oracle_id), change.accepted)
    except CheckRejected as rejected:
        raise _rejected(rejected)
    return _view(check_result(session, check))


@router.post("/checks/{check_id}/lines/{oracle_id}/take-in")
def take_card_in(check_id: int, oracle_id: str, user: CurrentUser, session: DatabaseSession) -> CheckView:
    """Puts one copy of a card scanned beyond the list onto the deck's main board (see `take_in`)."""
    try:
        check = own_check(session, user.id, check_id)
        take_in(session, user.id, check, parse_uuid(oracle_id))
    except (CheckRejected, DeckRejected, CollectionRejected) as rejected:
        raise _rejected(rejected)
    return _view(check_result(session, check))


@router.post("/checks/{check_id}/lines/{oracle_id}/take-out")
def take_card_out(check_id: int, oracle_id: str, user: CurrentUser, session: DatabaseSession) -> CheckView:
    """Takes one copy of a missing card off the deck's list (see `take_out`)."""
    try:
        check = own_check(session, user.id, check_id)
        take_out(session, user.id, check, parse_uuid(oracle_id))
    except (CheckRejected, DeckRejected, CollectionRejected) as rejected:
        raise _rejected(rejected)
    return _view(check_result(session, check))


@router.post("/checks/{check_id}/finish")
def finish_deck_check(check_id: int, user: CurrentUser, session: DatabaseSession) -> CheckView:
    """Ends the check and keeps its outcome for the deck's history."""
    try:
        return _view(finish_check(session, running_check(session, user.id, check_id)))
    except CheckRejected as rejected:
        raise _rejected(rejected)


@router.delete("/checks/{check_id}", status_code=204)
def discard_deck_check(check_id: int, user: CurrentUser, session: DatabaseSession) -> None:
    """Deletes the check with everything it counted."""
    try:
        discard_check(session, own_check(session, user.id, check_id))
    except CheckRejected as rejected:
        raise _rejected(rejected)
