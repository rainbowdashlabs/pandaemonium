from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.cards import Card
from db.collection import CollectionEntry
from db.deck_checks import DeckCheck, DeckCheckLine
from db.decks import Deck, DeckCard
from services.collection import add_cards
from services.deck_scan import deck_location, scan_into_deck
from services.decks import change_card, own_deck

CHECKED_BOARDS = ("commander", "main")
SIDE = "side"
TAKE_OUT_ORDER = ("main", "side", "commander")


class CheckRejected(ValueError):
    """A deck check action breaks a rule; the message is a key of the frontend's catalogue."""


@dataclass(frozen=True)
class CheckLine:
    """
    One card of a check: how many copies the list holds in the checked boards (`expected`), how
    many were scanned, whether a difference is accepted, and the card with the boards it is on.
    """

    card: Card
    boards: tuple[str, ...]
    expected: int
    scanned: int
    accepted: bool

    @property
    def missing(self) -> int:
        return max(0, self.expected - self.scanned)

    @property
    def extra(self) -> int:
        return max(0, self.scanned - self.expected)

    @property
    def ticked(self) -> int:
        return min(self.expected, self.scanned)


@dataclass(frozen=True)
class CheckResult:
    """A check with every card it covers: the list's cards in the checked boards and every card scanned."""

    check: DeckCheck
    lines: list[CheckLine]

    @property
    def expected(self) -> int:
        return sum(line.expected for line in self.lines)

    @property
    def ticked(self) -> int:
        return sum(line.ticked for line in self.lines)

    @property
    def missing(self) -> int:
        return sum(line.missing for line in self.lines if not line.accepted)

    @property
    def extra(self) -> int:
        return sum(line.extra for line in self.lines if not line.accepted)


def start_check(session: Session, user_id: int, deck_id: int, include_side: bool) -> DeckCheck:
    """
    The deck's running check, or a new one: commander and main board, with the sideboard when
    `include_side`; the maybe board never counts. A deck has one running check at a time, so a
    paused check is taken up again rather than started twice.
    """
    own_deck(session, user_id, deck_id)
    running = select(DeckCheck).where(DeckCheck.deck_id == deck_id, DeckCheck.finished_at.is_(None))
    found = session.scalar(running)
    if found is not None:
        return found
    check = DeckCheck(user_id=user_id, deck_id=deck_id, started_at=datetime.now(UTC), include_side=include_side)
    try:
        with session.begin_nested():
            session.add(check)
            session.flush()
    except IntegrityError:
        return session.scalars(running).one()
    return check


def own_check(session: Session, user_id: int, check_id: int) -> DeckCheck:
    """The user's check of this id; checks of other users count as missing."""
    check = session.get(DeckCheck, check_id)
    if check is None or check.user_id != user_id:
        raise CheckRejected("check.notFound")
    return check


def running_check(session: Session, user_id: int, check_id: int) -> DeckCheck:
    """The user's check of this id while it runs; a finished check takes no more scans or changes."""
    check = own_check(session, user_id, check_id)
    if check.finished_at is not None:
        raise CheckRejected("check.finished")
    return check


def deck_checks(session: Session, user_id: int, deck_id: int) -> list[DeckCheck]:
    """The deck's checks, newest first."""
    own_deck(session, user_id, deck_id)
    return list(session.scalars(select(DeckCheck).where(DeckCheck.deck_id == deck_id)
                                .order_by(DeckCheck.started_at.desc(), DeckCheck.id.desc())))


def tick(session: Session, check: DeckCheck, oracle_id: str, printing_id: str | None = None) -> DeckCheckLine:
    """Counts one scanned copy of the card for the check, by card, whatever its printing or language."""
    if session.get(Card, oracle_id) is None:
        raise CheckRejected("card.notFound")
    line = session.get(DeckCheckLine, (check.id, oracle_id), with_for_update=True)
    if line is None:
        line = DeckCheckLine(check_id=check.id, oracle_id=oracle_id, scanned=0, accepted=False)
        session.add(line)
    line.scanned += 1
    line.printing_id = printing_id or line.printing_id
    session.flush()
    return line


def untick(session: Session, check: DeckCheck, oracle_id: str) -> None:
    """Takes back one scanned copy of the card."""
    line = session.get(DeckCheckLine, (check.id, oracle_id), with_for_update=True)
    if line is None or line.scanned < 1:
        raise CheckRejected("check.nothingScanned")
    line.scanned -= 1
    session.flush()


def check_result(session: Session, check: DeckCheck) -> CheckResult:
    """The check's cards: those of the deck's checked boards with their counts, and every card scanned beyond them."""
    boards = CHECKED_BOARDS + ((SIDE,) if check.include_side else ())
    expected: dict[str, int] = {}
    on_boards: dict[str, list[str]] = {}
    cards: dict[str, Card] = {}
    for deck_card, card in session.execute(select(DeckCard, Card).join(Card, Card.oracle_id == DeckCard.oracle_id)
                                           .where(DeckCard.deck_id == check.deck_id, DeckCard.board.in_(boards))):
        expected[card.oracle_id] = expected.get(card.oracle_id, 0) + deck_card.quantity
        on_boards.setdefault(card.oracle_id, []).append(deck_card.board)
        cards[card.oracle_id] = card
    scanned: dict[str, DeckCheckLine] = {}
    for line, card in session.execute(select(DeckCheckLine, Card).join(Card, Card.oracle_id == DeckCheckLine.oracle_id)
                                      .where(DeckCheckLine.check_id == check.id)):
        scanned[card.oracle_id] = line
        cards[card.oracle_id] = card
    lines = [CheckLine(card=card, boards=tuple(sorted(on_boards.get(oracle_id, []), key=TAKE_OUT_ORDER.index)),
                       expected=expected.get(oracle_id, 0),
                       scanned=scanned[oracle_id].scanned if oracle_id in scanned else 0,
                       accepted=scanned[oracle_id].accepted if oracle_id in scanned else False)
             for oracle_id, card in cards.items()]
    return CheckResult(check=check, lines=sorted((line for line in lines if line.expected or line.scanned),
                                                 key=lambda line: line.card.name))


def accept(session: Session, check: DeckCheck, oracle_id: str, accepted: bool) -> None:
    """Marks the card's difference to the list as accepted as it is, or no longer."""
    line = session.get(DeckCheckLine, (check.id, oracle_id))
    if line is None:
        if session.get(Card, oracle_id) is None:
            raise CheckRejected("card.notFound")
        line = DeckCheckLine(check_id=check.id, oracle_id=oracle_id, scanned=0, accepted=False)
        session.add(line)
    line.accepted = accepted
    session.flush()
    _store_counts(session, check)


def take_in(session: Session, user_id: int, check: DeckCheck, oracle_id: str) -> None:
    """
    Puts one copy of a card scanned beyond the list onto the deck's main board, as scanning into the
    deck does: its copy goes to the deck's location, taken from the stock where the stock holds one.
    Only while the check still finds more copies scanned than the list holds.
    """
    deck = own_deck(session, user_id, check.deck_id)
    locked = session.get(DeckCheckLine, (check.id, oracle_id), with_for_update=True)
    line = _line(session, check, oracle_id) if locked is not None else None
    if line is None or line.extra < 1:
        raise CheckRejected("check.nothingExtra")
    scan_into_deck(session, user_id, deck, oracle_id, locked.printing_id, True)
    _store_counts(session, check)


def take_out(session: Session, user_id: int, check: DeckCheck, oracle_id: str) -> None:
    """
    Takes one copy of a card the check found missing off the deck's list (the main board first,
    then the sideboard, then the commander), and one copy of it at the deck's location goes to no
    location, since it is not where the deck lies. Only while the check still finds copies missing.
    """
    deck = own_deck(session, user_id, check.deck_id)
    session.execute(select(Deck.id).where(Deck.id == deck.id).with_for_update())
    line = _line(session, check, oracle_id)
    if line is None or line.missing < 1:
        raise CheckRejected("check.nothingMissing")
    boards = set(session.scalars(select(DeckCard.board).where(DeckCard.deck_id == deck.id, DeckCard.oracle_id == oracle_id)))
    board = next((board for board in TAKE_OUT_ORDER if board in boards), None)
    if board is None:
        raise CheckRejected("check.notInDeck")
    change_card(session, deck, oracle_id, board, -1)
    _move_copy_out(session, user_id, deck, oracle_id)
    _store_counts(session, check)


def _move_copy_out(session: Session, user_id: int, deck: Deck, oracle_id: str) -> None:
    location = deck_location(session, deck)
    entry = session.scalar(select(CollectionEntry).where(
        CollectionEntry.user_id == user_id, CollectionEntry.oracle_id == oracle_id,
        CollectionEntry.location_id == location.id).order_by(CollectionEntry.id).limit(1))
    if entry is None:
        return
    printing_id, foil = entry.printing_id, entry.foil
    if entry.quantity <= 1:
        session.delete(entry)
    else:
        entry.quantity -= 1
    session.flush()
    add_cards(session, user_id, oracle_id, 1, None, printing_id, foil)


def _line(session: Session, check: DeckCheck, oracle_id: str) -> CheckLine | None:
    """The check's line of the card as the check sees it now, if it covers the card."""
    return next((line for line in check_result(session, check).lines if line.card.oracle_id == oracle_id), None)


def _store_counts(session: Session, check: DeckCheck) -> None:
    """Keeps a finished check's counts current after its result was acted on, for the deck's history."""
    if check.finished_at is None:
        return
    session.flush()
    result = check_result(session, check)
    check.missing, check.extra = result.missing, result.extra


def finish_check(session: Session, check: DeckCheck) -> CheckResult:
    """Ends the check and keeps how many copies were missing and too many, leaving accepted differences out."""
    result = check_result(session, check)
    check.finished_at = datetime.now(UTC)
    check.missing, check.extra = result.missing, result.extra
    session.flush()
    return result


def discard_check(session: Session, check: DeckCheck) -> None:
    """Deletes the check with everything it counted."""
    session.execute(delete(DeckCheck).where(DeckCheck.id == check.id))
    session.flush()
