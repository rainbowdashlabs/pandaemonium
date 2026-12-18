from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.collection import CollectionEntry, Location


MAX_QUANTITY = 9999


class CollectionRejected(ValueError):
    """A change to a collection breaks a rule; the message is a key of the frontend's catalogue."""


def own_location(session: Session, user_id: int, location_id: int | None) -> Location | None:
    """The user's location of this id; None for no location; rejects locations of other users."""
    if location_id is None:
        return None
    location = session.get(Location, location_id)
    if location is None or location.user_id != user_id:
        raise CollectionRejected("location.notFound")
    return location


def add_cards(session: Session, user_id: int, oracle_id: str, quantity: int, location_id: int | None = None,
              printing_id: str | None = None, foil: bool = False) -> CollectionEntry:
    """
    Adds copies of a card. The same card at the same location, of the same printing and finish
    raises the quantity of the existing entry instead of adding one, also under concurrent adds.
    """
    if quantity < 1:
        raise CollectionRejected("collection.quantity")
    own_location(session, user_id, location_id)
    entry_id = _insert_merging(session, user_id, location_id, [(oracle_id, printing_id, foil, quantity)])[0]
    session.expire_all()
    return session.get(CollectionEntry, entry_id)


def add_many(session: Session, user_id: int, location_id: int | None,
             lines: Iterable[tuple[str, str | None, bool, int]]) -> int:
    """
    Adds many cards at one location in one statement, each line as (card, printing, foil,
    quantity), merging like `add_cards`. Lines must not repeat a slot. Returns the number of copies.
    """
    own_location(session, user_id, location_id)
    rows = [line for line in lines if line[3] > 0]
    for start in range(0, len(rows), 1000):
        _insert_merging(session, user_id, location_id, rows[start:start + 1000])
    return sum(min(line[3], MAX_QUANTITY) for line in rows)


def _insert_merging(session: Session, user_id: int, location_id: int | None,
                    lines: list[tuple[str, str | None, bool, int]]) -> list[int]:
    """Inserts the lines, raising the quantity of slots that exist, capped at MAX_QUANTITY; returns the entry ids."""
    now = datetime.now(UTC)
    statement = insert(CollectionEntry).values([
        {"user_id": user_id, "oracle_id": oracle_id, "location_id": location_id, "printing_id": printing_id,
         "foil": foil, "quantity": min(quantity, MAX_QUANTITY), "created_at": now, "updated_at": now}
        for oracle_id, printing_id, foil, quantity in lines])
    statement = statement.on_conflict_do_update(
        index_elements=["user_id", "oracle_id", "location_id", "printing_id", "foil"],
        set_={"quantity": func.least(CollectionEntry.quantity + statement.excluded.quantity, MAX_QUANTITY),
              "updated_at": now},
    ).returning(CollectionEntry.id)
    return list(session.execute(statement).scalars())


def own_entry(session: Session, user_id: int, entry_id: int) -> CollectionEntry:
    """The user's entry of this id; entries of other users count as missing."""
    entry = session.get(CollectionEntry, entry_id)
    if entry is None or entry.user_id != user_id:
        raise CollectionRejected("collection.notFound")
    return entry


def change_entry(session: Session, entry: CollectionEntry, quantity: int | None, location_id: int | None,
                 move: bool) -> CollectionEntry | None:
    """
    Sets the quantity (zero removes the entry) and, with `move`, the location. Moving onto a slot
    that already holds the same card, printing and finish merges both entries. Returns the entry
    that holds the cards afterwards, None if they are gone.
    """
    if quantity is not None and not 0 <= quantity <= MAX_QUANTITY:
        raise CollectionRejected("collection.quantity")
    if quantity == 0:
        session.delete(entry)
        return None
    if quantity is not None:
        entry.quantity = quantity
    entry.updated_at = datetime.now(UTC)
    if move and location_id != entry.location_id:
        own_location(session, entry.user_id, location_id)
        twin = session.scalar(select(CollectionEntry).where(
            CollectionEntry.user_id == entry.user_id, CollectionEntry.oracle_id == entry.oracle_id,
            CollectionEntry.location_id.is_(None) if location_id is None else CollectionEntry.location_id == location_id,
            CollectionEntry.printing_id.is_(None) if entry.printing_id is None else CollectionEntry.printing_id == entry.printing_id,
            CollectionEntry.foil == entry.foil, CollectionEntry.id != entry.id))
        if twin is not None:
            twin.quantity = min(twin.quantity + entry.quantity, MAX_QUANTITY)
            twin.updated_at = entry.updated_at
            session.delete(entry)
            return twin
        entry.location_id = location_id
    return entry


def refinish_copy(session: Session, entry: CollectionEntry, foil: bool) -> CollectionEntry:
    """
    Turns one copy of the entry into the other finish, as when a scanned card turns out to be foil:
    the entry loses that copy (and goes once empty) and the copy joins the entry of the same card,
    location and printing in that finish, or a new one. Returns the entry holding the copy now; the
    entry itself when it is in that finish already.
    """
    if entry.foil == foil:
        return entry
    user_id, oracle_id, location_id, printing_id = entry.user_id, entry.oracle_id, entry.location_id, entry.printing_id
    if entry.quantity <= 1:
        session.delete(entry)
    else:
        entry.quantity -= 1
        entry.updated_at = datetime.now(UTC)
    session.flush()
    return add_cards(session, user_id, oracle_id, 1, location_id, printing_id, foil)


def merge_printings(session: Session, user_id: int, oracle_id: str, location_id: int | None) -> list[CollectionEntry]:
    """
    Merges all entries of a card at one location into one entry without a printing per finish
    (foil stays apart from non-foil), so reprints booked as different printings become one line.
    The location must be the user's; more than MAX_QUANTITY copies in one entry are refused.
    Returns the entries that hold the cards afterwards.
    """
    own_location(session, user_id, location_id)
    entries = session.scalars(select(CollectionEntry).where(
        CollectionEntry.user_id == user_id, CollectionEntry.oracle_id == oracle_id,
        CollectionEntry.location_id.is_(None) if location_id is None else CollectionEntry.location_id == location_id,
    ).order_by(CollectionEntry.id)).all()
    merged = []
    for foil in (False, True):
        group = [entry for entry in entries if entry.foil == foil]
        if not group:
            continue
        keeper = next((entry for entry in group if entry.printing_id is None), group[0])
        total = sum(entry.quantity for entry in group)
        if total > MAX_QUANTITY:
            raise CollectionRejected("collection.quantity")
        keeper.quantity = total
        keeper.printing_id = None
        keeper.updated_at = datetime.now(UTC)
        for entry in group:
            if entry is not keeper:
                session.delete(entry)
        merged.append(keeper)
    session.flush()
    return merged
