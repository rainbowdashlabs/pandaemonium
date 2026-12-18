from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.cards import Card
from db.collection import CollectionEntry, Location
from db.decks import Deck, DeckCard
from services.card_list import MatchedLine
from services.collection import MAX_QUANTITY
from services.deck_rules import DeckLine
from services.formats import BOARDS, FORMATS


class DeckRejected(ValueError):
    """A change to a deck breaks a rule; the message is a key of the frontend's catalogue."""


@dataclass
class Ownership:
    """
    How a card of a deck is covered by the collection: copies owned, copies this deck plays and
    the other decks that play it, with their copies. `status` sums it up: `owned` when the copies
    cover this deck and all others, `shared` when they cover this deck only if the other decks
    give theirs up, `partial` when they fall short of this deck, `missing` when there are none.
    """

    owned: int
    needed: int
    other_decks: list[tuple[str, int]] = field(default_factory=list)
    locations: list[tuple[str | None, int]] = field(default_factory=list)

    @property
    def status(self) -> str:
        elsewhere = sum(quantity for _, quantity in self.other_decks)
        if self.owned == 0:
            return "missing"
        if self.owned < self.needed:
            return "partial"
        if self.owned < self.needed + elsewhere:
            return "shared"
        return "owned"


def own_deck(session: Session, user_id: int, deck_id: int) -> Deck:
    """The user's deck of this id; decks of other users count as missing."""
    deck = session.get(Deck, deck_id)
    if deck is None or deck.user_id != user_id:
        raise DeckRejected("deck.notFound")
    return deck


def check_format(format_name: str) -> str:
    if format_name not in FORMATS:
        raise DeckRejected("deck.format")
    return format_name


def deck_lines(session: Session, deck: Deck) -> list[tuple[DeckCard, Card]]:
    """The deck's cards with their card data, by board and name."""
    order = {board: index for index, board in enumerate(BOARDS)}
    rows = session.execute(select(DeckCard, Card).join(Card, Card.oracle_id == DeckCard.oracle_id)
                           .where(DeckCard.deck_id == deck.id)).all()
    return sorted(rows, key=lambda row: (order[row[0].board], row[1].name))


def rule_lines(rows: list[tuple[DeckCard, Card]]) -> list[DeckLine]:
    return [DeckLine(card=card, board=line.board, quantity=line.quantity) for line, card in rows]


def ownership(session: Session, deck: Deck, oracle_ids: set[str]) -> dict[str, Ownership]:
    """How the user's collection and other decks cover each of the given cards; the maybe board needs nothing."""
    if not oracle_ids:
        return {}
    needed = dict(session.execute(
        select(DeckCard.oracle_id, func.sum(DeckCard.quantity))
        .where(DeckCard.deck_id == deck.id, DeckCard.board != "maybe", DeckCard.oracle_id.in_(oracle_ids))
        .group_by(DeckCard.oracle_id)).all())
    others: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for oracle_id, name, quantity in session.execute(
            select(DeckCard.oracle_id, Deck.name, func.sum(DeckCard.quantity))
            .join(Deck, Deck.id == DeckCard.deck_id)
            .where(Deck.user_id == deck.user_id, Deck.id != deck.id, DeckCard.board != "maybe",
                   DeckCard.oracle_id.in_(oracle_ids))
            .group_by(DeckCard.oracle_id, Deck.id, Deck.name).order_by(Deck.name, Deck.id)):
        others[oracle_id].append((name, int(quantity)))
    places: dict[str, list[tuple[str | None, int]]] = defaultdict(list)
    for oracle_id, location, quantity in session.execute(
            select(CollectionEntry.oracle_id, Location.name, func.sum(CollectionEntry.quantity))
            .outerjoin(Location, Location.id == CollectionEntry.location_id)
            .where(CollectionEntry.user_id == deck.user_id, CollectionEntry.oracle_id.in_(oracle_ids))
            .group_by(CollectionEntry.oracle_id, Location.name).order_by(Location.name.nulls_last())):
        places[oracle_id].append((location, int(quantity)))
    return {oracle_id: Ownership(owned=sum(quantity for _, quantity in places[oracle_id]),
                                 needed=int(needed.get(oracle_id, 0)),
                                 other_decks=others[oracle_id], locations=places[oracle_id])
            for oracle_id in oracle_ids}


def _check_card(session: Session, oracle_id: str, board: str) -> None:
    if board not in BOARDS:
        raise DeckRejected("deck.board")
    if session.get(Card, oracle_id) is None:
        raise DeckRejected("card.notFound")


def _remove(session: Session, deck: Deck, oracle_id: str, board: str) -> None:
    session.execute(delete(DeckCard).where(DeckCard.deck_id == deck.id, DeckCard.oracle_id == oracle_id,
                                           DeckCard.board == board))


def set_card(session: Session, deck: Deck, oracle_id: str, board: str, quantity: int) -> None:
    """Sets how many copies of a card a board holds; zero removes the card from the board."""
    _check_card(session, oracle_id, board)
    if not 0 <= quantity <= MAX_QUANTITY:
        raise DeckRejected("deck.quantity")
    if quantity == 0:
        _remove(session, deck, oracle_id, board)
    else:
        statement = insert(DeckCard).values(deck_id=deck.id, oracle_id=oracle_id, board=board, quantity=quantity)
        session.execute(statement.on_conflict_do_update(constraint="uq_deck_card_deck_id",
                                                        set_={"quantity": quantity}))
    touch(deck)


def change_card(session: Session, deck: Deck, oracle_id: str, board: str, delta: int) -> None:
    """
    Adds `delta` copies in one statement, or removes them with the row locked, so quick clicks that
    reach the server in any order all count; at zero or below the card leaves the board.
    """
    _check_card(session, oracle_id, board)
    if delta > 0:
        statement = insert(DeckCard).values(deck_id=deck.id, oracle_id=oracle_id, board=board,
                                            quantity=min(delta, MAX_QUANTITY))
        session.execute(statement.on_conflict_do_update(
            constraint="uq_deck_card_deck_id",
            set_={"quantity": func.least(DeckCard.quantity + delta, MAX_QUANTITY)}))
    elif delta < 0:
        line = session.scalar(select(DeckCard).where(DeckCard.deck_id == deck.id, DeckCard.oracle_id == oracle_id,
                                                     DeckCard.board == board).with_for_update())
        if line is not None and line.quantity + delta <= 0:
            session.delete(line)
        elif line is not None:
            line.quantity += delta
    touch(deck)


def move_card(session: Session, deck: Deck, oracle_id: str, source: str, target: str) -> None:
    """Moves all copies of a card from one board to another in one transaction, adding to copies already there."""
    _check_card(session, oracle_id, source)
    _check_card(session, oracle_id, target)
    line = session.scalar(select(DeckCard).where(DeckCard.deck_id == deck.id, DeckCard.oracle_id == oracle_id,
                                                 DeckCard.board == source).with_for_update())
    if line is None or source == target:
        return
    quantity = line.quantity
    session.delete(line)
    session.flush()
    change_card(session, deck, oracle_id, target, quantity)


def add_lines(session: Session, deck: Deck, lines: list[MatchedLine], replace: bool) -> int:
    """
    Adds matched list lines to their boards, raising quantities of cards already there; `replace`
    empties the deck first. Returns the number of copies added.
    """
    if replace:
        session.execute(delete(DeckCard).where(DeckCard.deck_id == deck.id))
    totals: dict[tuple[str, str], int] = defaultdict(int)
    for line in lines:
        totals[(line.oracle_id, line.board)] += line.quantity
    if totals:
        statement = insert(DeckCard).values([
            {"deck_id": deck.id, "oracle_id": oracle_id, "board": board, "quantity": min(quantity, MAX_QUANTITY)}
            for (oracle_id, board), quantity in totals.items()])
        session.execute(statement.on_conflict_do_update(
            constraint="uq_deck_card_deck_id",
            set_={"quantity": func.least(DeckCard.quantity + statement.excluded.quantity, MAX_QUANTITY)}))
    touch(deck)
    return sum(totals.values())


EXPORT_SECTIONS = {"commander": "Commander", "main": "Deck", "side": "Sideboard", "maybe": "Maybeboard"}
FULL_NAME_LAYOUTS = {"split", "aftermath"}


def export_name(card: Card) -> str:
    """The name a deck list uses: the front face of a double-faced card, the full name of a split or aftermath card such as `Fire // Ice`."""
    return card.name if card.layout in FULL_NAME_LAYOUTS else card.name.split(" // ")[0]


def export_text(rows: list[tuple[DeckCard, Card]]) -> str:
    """The deck as a text list in sections, as Moxfield, Archidekt and Arena read it."""
    sections = []
    for board in BOARDS:
        lines = [f"{line.quantity} {export_name(card)}" for line, card in rows if line.board == board]
        if lines:
            sections.append("\n".join([EXPORT_SECTIONS[board], *lines]))
    return "\n\n".join(sections) + "\n"


def touch(deck: Deck) -> None:
    deck.updated_at = datetime.now(UTC)
