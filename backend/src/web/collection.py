from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError

from db.captures import ScanCapture
from db.cards import Card, Printing
from db.collection import CollectionEntry, Location
from services.card_list import CardMatcher, parse_list
from services.captures import CaptureRejected, label_capture, open_capture
from services.collection import (MAX_QUANTITY, CollectionRejected, add_cards, add_many, change_entry, merge_printings,
                                 own_entry, own_location, refinish_copy)
from services.deck_rules import is_basic_land
from services.ids import as_uuid
from web.auth import CurrentUser, DatabaseSession
from web.cards import CardSummary, identity_condition, name_condition, parse_uuid, tag_condition

router = APIRouter(tags=["collection"])

LocationName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class LocationView(BaseModel):
    id: int
    name: str
    cards: int


class LocationChange(BaseModel):
    name: LocationName


class EntryView(BaseModel):
    """Copies of a card in the collection."""

    id: int
    card: CardSummary
    quantity: int
    foil: bool
    location_id: int | None
    location: str | None
    printing_id: str | None
    set_code: str | None
    lang: str | None = None
    printed_name: str | None = None
    price_eur: float | None = None
    capture_id: str | None = None
    updated_at: datetime


class EntryPage(BaseModel):
    total_entries: int
    total_cards: int
    total_value_eur: float = 0.0
    entries: list[EntryView]


class NewEntry(BaseModel):
    oracle_id: str
    quantity: int = Field(default=1, ge=1, le=MAX_QUANTITY)
    location_id: int | None = None
    printing_id: str | None = None
    foil: bool = False
    capture_id: str | None = None


class PrintingMerge(BaseModel):
    oracle_id: str
    location_id: int | None = None


class EntryChange(BaseModel):
    """`location_id` moves the entry only when the field is present, so it can move to no location."""

    quantity: int | None = Field(default=None, ge=0, le=MAX_QUANTITY)
    location_id: int | None = None


class Finish(BaseModel):
    """The finish one copy is to have."""

    foil: bool


class ListImport(BaseModel):
    content: str = Field(max_length=5_000_000)
    location_id: int | None = None
    apply: bool = False


class ImportLine(BaseModel):
    oracle_id: str
    name: str
    quantity: int
    foil: bool
    printing_id: str | None


class ImportResult(BaseModel):
    """What a list contains; with `apply` it is in the collection now."""

    applied: bool
    cards: int
    lines: list[ImportLine]
    unmatched: list[str]


def _rejected(rejected: CollectionRejected) -> HTTPException:
    return HTTPException(status_code=404 if rejected.args[0].endswith("notFound") else 400, detail=str(rejected))


@router.get("/locations")
def list_locations(user: CurrentUser, session: DatabaseSession) -> list[LocationView]:
    """The user's locations with how many cards each holds, by name."""
    counts = dict(session.execute(
        select(CollectionEntry.location_id, func.sum(CollectionEntry.quantity))
        .where(CollectionEntry.user_id == user.id).group_by(CollectionEntry.location_id)).all())
    locations = session.scalars(select(Location).where(Location.user_id == user.id).order_by(func.lower(Location.name)))
    return [LocationView(id=location.id, name=location.name, cards=counts.get(location.id, 0)) for location in locations]


@router.post("/locations", status_code=201)
def create_location(change: LocationChange, user: CurrentUser, session: DatabaseSession) -> LocationView:
    """Creates a location; names are unique per user."""
    location = Location(user_id=user.id, name=change.name)
    session.add(location)
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(status_code=400, detail="location.nameTaken")
    return LocationView(id=location.id, name=location.name, cards=0)


@router.patch("/locations/{location_id}")
def rename_location(location_id: int, change: LocationChange, user: CurrentUser,
                    session: DatabaseSession) -> LocationView:
    """Renames a location."""
    try:
        location = own_location(session, user.id, location_id)
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    location.name = change.name
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(status_code=400, detail="location.nameTaken")
    cards = session.scalar(select(func.coalesce(func.sum(CollectionEntry.quantity), 0))
                           .where(CollectionEntry.location_id == location.id))
    return LocationView(id=location.id, name=location.name, cards=cards)


@router.delete("/locations/{location_id}", status_code=204)
def delete_location(location_id: int, user: CurrentUser, session: DatabaseSession) -> None:
    """
    Deletes a location; its cards stay in the collection without a location. Where the same card
    already lies without a location, both entries are merged.
    """
    try:
        location = own_location(session, user.id, location_id)
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    for entry in session.scalars(select(CollectionEntry).where(CollectionEntry.location_id == location.id)).all():
        change_entry(session, entry, None, None, move=True)
    session.flush()
    session.delete(location)


def unit_price(entry: CollectionEntry, card: Card, printing: Printing | None) -> Decimal | None:
    """
    The price of one copy of an entry: of its printing in its finish, else (no printing, or no
    price for it) the card's cheapest price.
    """
    own = None if printing is None else (printing.price_eur_foil if entry.foil else printing.price_eur)
    return own if own is not None else card.price_eur


UNIT_PRICE = func.coalesce(case((CollectionEntry.foil, Printing.price_eur_foil), else_=Printing.price_eur), Card.price_eur)


def _entry_view(entry: CollectionEntry, card: Card, location: Location | None, printing: Printing | None) -> EntryView:
    return EntryView(id=entry.id, card=CardSummary.of(card), quantity=entry.quantity, foil=entry.foil,
                     location_id=entry.location_id, location=location.name if location else None,
                     printing_id=entry.printing_id, set_code=printing.set_code if printing else None,
                     lang=printing.lang if printing else None,
                     printed_name=printing.printed_name if printing else None,
                     price_eur=float(price) if (price := unit_price(entry, card, printing)) is not None else None,
                     updated_at=entry.updated_at)


@router.get("/collection")
def list_collection(
        user: CurrentUser, session: DatabaseSession,
        q: Annotated[str, Query(max_length=200)] = "",
        tag: Annotated[str | None, Query(max_length=48)] = None,
        identity: Annotated[str | None, Query(max_length=5, pattern="^[WUBRGCwubrgc]*$")] = None,
        location: Annotated[str | None, Query(pattern="^(none|[0-9]{1,9})$")] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 60,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> EntryPage:
    """
    The user's collection, by card name, filtered like the card search plus by location (`none`
    for cards without one). The totals count entries, copies and their value in EUR (see
    `unit_price`; copies without a known price count nothing) of the whole filtered collection.
    """
    conditions = [CollectionEntry.user_id == user.id]
    if q.strip():
        conditions.append(name_condition(q.strip()))
    if tag:
        conditions.append(tag_condition(tag))
    if identity:
        conditions.append(identity_condition(identity))
    if location == "none":
        conditions.append(CollectionEntry.location_id.is_(None))
    elif location is not None:
        conditions.append(CollectionEntry.location_id == int(location))

    def joined(statement):
        return statement.join(Card, Card.oracle_id == CollectionEntry.oracle_id).where(*conditions)

    totals = session.execute(joined(select(
        func.count(), func.coalesce(func.sum(CollectionEntry.quantity), 0),
        func.coalesce(func.sum(CollectionEntry.quantity * UNIT_PRICE), 0)).select_from(CollectionEntry))
        .outerjoin(Printing, Printing.scryfall_id == CollectionEntry.printing_id)).one()
    rows = session.execute(
        joined(select(CollectionEntry, Card, Location, Printing).select_from(CollectionEntry))
        .outerjoin(Location, Location.id == CollectionEntry.location_id)
        .outerjoin(Printing, Printing.scryfall_id == CollectionEntry.printing_id)
        .order_by(Card.name, CollectionEntry.id).limit(limit).offset(offset)).all()
    latest = _latest_captures(session, [row[0].id for row in rows])
    return EntryPage(total_entries=totals[0], total_cards=totals[1], total_value_eur=float(totals[2]),
                     entries=[_entry_view(*row).model_copy(update={"capture_id": latest.get(row[0].id)}) for row in rows])


def _latest_captures(session, entry_ids: list[int]) -> dict[int, str]:
    """The newest kept scan of each of these entries, by entry."""
    if not entry_ids:
        return {}
    return dict(session.execute(
        select(ScanCapture.entry_id, ScanCapture.id).where(ScanCapture.entry_id.in_(entry_ids))
        .distinct(ScanCapture.entry_id).order_by(ScanCapture.entry_id, ScanCapture.captured_at.desc())).all())


@router.post("/collection", status_code=201)
def add_to_collection(new: NewEntry, user: CurrentUser, session: DatabaseSession) -> EntryView:
    """
    Adds copies of a card; the same card, location, printing and finish raise the existing quantity.
    With `capture_id` the card answers that open review of a scan (see `label_capture`).
    """
    card = session.get(Card, parse_uuid(new.oracle_id))
    if card is None:
        raise HTTPException(status_code=404, detail="card.notFound")
    printing_id = as_uuid(new.printing_id)
    printing = session.get(Printing, printing_id) if printing_id else None
    if new.printing_id and (printing is None or printing.oracle_id != card.oracle_id):
        raise HTTPException(status_code=400, detail="collection.printing")
    try:
        if new.capture_id:
            open_capture(session, user.id, new.capture_id)
        entry = add_cards(session, user.id, card.oracle_id, new.quantity, new.location_id,
                          printing.scryfall_id if printing else None, new.foil)
        if new.capture_id:
            label_capture(session, user.id, new.capture_id, card.oracle_id, printing_id=entry.printing_id,
                          foil=entry.foil, entry_id=entry.id)
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    except CaptureRejected as rejected:
        raise HTTPException(status_code=404 if str(rejected).endswith("notFound") else 409, detail=str(rejected))
    location = session.get(Location, entry.location_id) if entry.location_id else None
    return _entry_view(entry, card, location, printing)


def _changed_view(session, entry: CollectionEntry | None) -> EntryView | None:
    """The view of an entry after a change, or nothing once it is gone."""
    if entry is None:
        return None
    session.flush()
    return _entry_view(entry, session.get(Card, entry.oracle_id),
                       session.get(Location, entry.location_id) if entry.location_id else None,
                       session.get(Printing, entry.printing_id) if entry.printing_id else None)


@router.patch("/collection/{entry_id}")
def change_collection_entry(entry_id: int, change: EntryChange, user: CurrentUser,
                            session: DatabaseSession) -> EntryView | None:
    """Changes quantity or location of an entry; quantity 0 removes it and returns nothing."""
    try:
        entry = own_entry(session, user.id, entry_id)
        result = change_entry(session, entry, change.quantity, change.location_id,
                              move="location_id" in change.model_fields_set)
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    return _changed_view(session, result)


@router.post("/collection/{entry_id}/finish")
def refinish_collection_copy(entry_id: int, finish: Finish, user: CurrentUser, session: DatabaseSession) -> EntryView:
    """Turns one copy of the entry into foil or not (see `refinish_copy`) and returns the entry holding it now."""
    try:
        result = refinish_copy(session, own_entry(session, user.id, entry_id), finish.foil)
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    return _changed_view(session, result)


@router.post("/collection/{entry_id}/take-one")
def take_one_copy(entry_id: int, user: CurrentUser, session: DatabaseSession) -> EntryView | None:
    """
    Takes one copy out of an entry, whatever its quantity is now, and returns the entry, or nothing
    once its last copy is gone: for undoing a sorted card, whose entry may have changed since it was
    booked.
    """
    try:
        entry = own_entry(session, user.id, entry_id)
        result = change_entry(session, entry, entry.quantity - 1, None, move=False)
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    return _changed_view(session, result)


@router.post("/collection/merge-printings")
def merge_collection_printings(merge: PrintingMerge, user: CurrentUser, session: DatabaseSession) -> list[EntryView]:
    """
    Merges a card's entries at one location into one entry without a printing per finish. Basic
    lands are refused: their printings are kept to show which artworks one owns. A scan booking the
    same card at that moment can collide with the merge; that answers 409, to be tried again.
    """
    card = session.get(Card, parse_uuid(merge.oracle_id))
    if card is None:
        raise HTTPException(status_code=404, detail="card.notFound")
    if is_basic_land(card):
        raise HTTPException(status_code=400, detail="collection.basicLand")
    try:
        entries = merge_printings(session, user.id, card.oracle_id, merge.location_id)
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    except IntegrityError:
        raise HTTPException(status_code=409, detail="collection.conflict")
    location = session.get(Location, merge.location_id) if merge.location_id else None
    return [_entry_view(entry, card, location, None) for entry in entries]


@router.delete("/collection/{entry_id}", status_code=204)
def remove_collection_entry(entry_id: int, user: CurrentUser, session: DatabaseSession) -> None:
    """Removes an entry with all its copies."""
    try:
        session.delete(own_entry(session, user.id, entry_id))
    except CollectionRejected as rejected:
        raise _rejected(rejected)


@router.post("/collection/import")
def import_list(body: ListImport, user: CurrentUser, session: DatabaseSession) -> ImportResult:
    """
    Reads a card list (CSV export or text list) and returns what it found; with `apply` the found
    cards are added to the collection at the given location in one statement.
    """
    try:
        own_location(session, user.id, body.location_id)
        parsed = CardMatcher(session).match(parse_list(body.content))
    except CollectionRejected as rejected:
        raise _rejected(rejected)
    except ValueError as invalid:
        raise HTTPException(status_code=400, detail=str(invalid))
    merged: dict[tuple, ImportLine] = {}
    for line in parsed.matched:
        key = (line.oracle_id, line.printing_id, line.foil)
        if key in merged:
            merged[key].quantity = min(merged[key].quantity + line.quantity, MAX_QUANTITY)
        else:
            merged[key] = ImportLine(oracle_id=line.oracle_id, name=line.name, quantity=line.quantity,
                                     foil=line.foil, printing_id=line.printing_id)
    if body.apply:
        add_many(session, user.id, body.location_id,
                 [(line.oracle_id, line.printing_id, line.foil, line.quantity) for line in merged.values()])
    return ImportResult(applied=body.apply, cards=sum(line.quantity for line in merged.values()),
                        lines=list(merged.values()), unmatched=parsed.unmatched)
