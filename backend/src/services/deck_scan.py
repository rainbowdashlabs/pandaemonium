from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.cards import Card, Printing
from db.collection import CollectionEntry, Location
from db.decks import Deck
from services.card_import import TOKEN_LAYOUTS
from services.collection import CollectionRejected, add_cards
from services.decks import change_card, own_deck

LOCATION_NAME_LENGTH = 80
DECK_SUFFIX = " (Deck)"


@dataclass(frozen=True)
class Source:
    """Where a copy taken from the collection came from: its location (None for none), printing and finish."""

    location_id: int | None
    printing_id: str | None
    foil: bool


@dataclass(frozen=True)
class DeckScan:
    """A card scanned into a deck: the collection entry at the deck's location, and where its copy came from (None if it was added)."""

    entry: CollectionEntry
    source: Source | None


def _is_token(session: Session, oracle_id: str) -> bool:
    card = session.get(Card, oracle_id)
    return card is not None and card.layout in TOKEN_LAYOUTS


def deck_location(session: Session, deck: Deck) -> Location:
    """
    The location where the deck's cards lie, made on first use with the deck's name, or with
    DECK_SUFFIX (and a number) when the user already has a location of that name.
    """
    if deck.location_id is not None:
        location = session.get(Location, deck.location_id)
        if location is not None:
            return location
    taken = set(session.scalars(select(Location.name).where(Location.user_id == deck.user_id)))
    base = deck.name[:LOCATION_NAME_LENGTH]
    candidates = [base, f"{deck.name[:LOCATION_NAME_LENGTH - len(DECK_SUFFIX)]}{DECK_SUFFIX}"]
    candidates += [f"{deck.name[:LOCATION_NAME_LENGTH - len(DECK_SUFFIX) - 4]}{DECK_SUFFIX} {number}"
                   for number in range(2, 1000)]
    name = next(candidate for candidate in candidates if candidate not in taken)
    location = Location(user_id=deck.user_id, name=name)
    session.add(location)
    session.flush()
    deck.location_id = location.id
    return location


def _deck_location_ids(session: Session, user_id: int) -> set[int]:
    return set(session.scalars(select(Deck.location_id).where(Deck.user_id == user_id, Deck.location_id.is_not(None))))


def _stock_entry(session: Session, user_id: int, oracle_id: str, printing_id: str | None,
                 foil: bool) -> CollectionEntry | None:
    """
    A copy of the card in the same finish in the user's stock, outside every deck's location: of
    the same printing if there is one, else the largest entry. Locked, so two scans do not take
    the same last copy.
    """
    excluded = _deck_location_ids(session, user_id)
    entries = session.scalars(select(CollectionEntry).where(
        CollectionEntry.user_id == user_id, CollectionEntry.oracle_id == oracle_id, CollectionEntry.foil == foil,
        CollectionEntry.location_id.is_(None) | CollectionEntry.location_id.not_in(excluded or {-1}),
    ).order_by(CollectionEntry.quantity.desc(), CollectionEntry.id).with_for_update()).all()
    same = [entry for entry in entries if printing_id is not None and entry.printing_id == printing_id]
    return (same or entries or [None])[0]


def scan_into_deck(session: Session, user_id: int, deck: Deck, oracle_id: str, printing_id: str | None,
                   from_stock: bool, foil: bool = False) -> DeckScan:
    """
    Puts one copy of a scanned card into the deck's main board and its copy at the deck's location;
    a token (Treasure and the like) only goes to the location, since no deck plays it.
    The copy is foil when `foil` is set. With `from_stock` it is taken from the stock (any location
    that belongs to no deck, a copy in the same finish) when
    the stock holds one, keeping that copy's printing and finish; otherwise it is added anew.
    """
    location = deck_location(session, deck)
    if not _is_token(session, oracle_id):
        change_card(session, deck, oracle_id, "main", 1)
    source_entry = _stock_entry(session, user_id, oracle_id, printing_id, foil) if from_stock else None
    if source_entry is None:
        return DeckScan(add_cards(session, user_id, oracle_id, 1, location.id, printing_id, foil), None)
    source = Source(source_entry.location_id, source_entry.printing_id, source_entry.foil)
    if source_entry.quantity <= 1:
        session.delete(source_entry)
    else:
        source_entry.quantity -= 1
    session.flush()
    return DeckScan(add_cards(session, user_id, oracle_id, 1, location.id, source.printing_id, source.foil), source)


def _checked_source(session: Session, user_id: int, oracle_id: str, source: Source) -> Source:
    """
    The source an undo puts the copy back to: a location deleted since stands for no location,
    while another user's location is refused; a printing must be one of the card's.
    """
    location = session.get(Location, source.location_id) if source.location_id is not None else None
    if location is not None and location.user_id != user_id:
        raise CollectionRejected("location.notFound")
    if source.printing_id is not None:
        printing = session.get(Printing, source.printing_id)
        if printing is None or printing.oracle_id != oracle_id:
            raise CollectionRejected("collection.printing")
    return Source(location.id if location else None, source.printing_id, source.foil)


def undo_deck_scan(session: Session, user_id: int, deck_id: int, entry_id: int, source: Source | None) -> None:
    """
    Takes back one scan into a deck: one copy less on the main board and at the deck's location,
    and the copy back where it came from (or gone, if it was added). The entry must lie at the
    deck's location, and the source location must be the user's.
    """
    deck = own_deck(session, user_id, deck_id)
    entry = session.get(CollectionEntry, entry_id, with_for_update=True)
    if entry is None or entry.user_id != user_id or deck.location_id is None or entry.location_id != deck.location_id:
        raise CollectionRejected("collection.notFound")
    if source is not None:
        source = _checked_source(session, user_id, entry.oracle_id, source)
    if not _is_token(session, entry.oracle_id):
        change_card(session, deck, entry.oracle_id, "main", -1)
    oracle_id = entry.oracle_id
    if entry.quantity <= 1:
        session.delete(entry)
    else:
        entry.quantity -= 1
    session.flush()
    if source is not None:
        add_cards(session, user_id, oracle_id, 1, source.location_id, source.printing_id, source.foil)
