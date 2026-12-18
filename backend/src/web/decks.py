from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select

from db.cards import Card, CardTag, Printing
from db.collection import CollectionEntry
from db.decks import Deck, DeckCard
from services.analysis import TARGETS_FILE, Check, analyse, load_targets
from services.card_list import CardMatcher, parse_list
from services.captures import CaptureRejected, label_capture, open_capture
from services.collection import MAX_QUANTITY, CollectionRejected
from services.combos import Combo, ComboCard, ComboError, ComboFinder
from services.deck_scan import Source, scan_into_deck, undo_deck_scan
from services.together import played_together
from services.deck_rules import check_deck, is_basic_land, other_formats
from services.decks import (DeckRejected, add_lines, change_card, check_format, deck_lines, export_text, move_card,
                            own_deck, ownership, rule_lines, set_card, touch)
from services.ids import as_uuid
from services.suggestions import deck_colors, suggest
from services.tag_catalogue import BY_NAME, TagKind
from web.auth import CurrentUser, DatabaseSession
from web.cards import CardSummary, parse_uuid
from web.settings import settings

router = APIRouter(tags=["decks"])

MAX_MECHANICS = 2
TARGETS = load_targets(settings.analysis_targets or TARGETS_FILE)

DeckName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class DeckSummary(BaseModel):
    id: int
    name: str
    format: str
    cards: int
    commanders: list[CardSummary]
    updated_at: datetime


class NewDeck(BaseModel):
    name: DeckName
    format: str = Field(max_length=32)


class DeckChange(BaseModel):
    name: DeckName | None = None
    format: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=5000)
    mechanics: list[str] | None = Field(default=None, max_length=MAX_MECHANICS)


class OwnershipView(BaseModel):
    status: str
    owned: int
    other_decks: list[tuple[str, int]]
    locations: list[tuple[str | None, int]]


class DeckCardView(BaseModel):
    """A card of the deck, with the printed names of its printings (a German one, say) for the deck's search."""

    card: CardSummary
    board: str
    quantity: int
    ownership: OwnershipView
    printed_names: list[str] = []


class IssueView(BaseModel):
    code: str
    params: dict


class FormatFit(BaseModel):
    """Another format the deck was checked against, and the rules it would break there."""

    format: str
    issues: list[IssueView]


class DeckDetail(BaseModel):
    """
    A deck with its cards, how the collection covers them and the rules it breaks; when it breaks
    any, how it would fare in the other formats of its kind (`other_formats`), fewest issues first.
    """

    id: int
    name: str
    format: str
    description: str
    mechanics: list[str]
    cards: list[DeckCardView]
    issues: list[IssueView]
    updated_at: datetime
    other_formats: list[FormatFit] = []


class CardChange(BaseModel):
    """Either sets `quantity` or adds `delta` (negative removes); `delta` keeps quick clicks from overwriting each other."""

    oracle_id: str
    board: str = Field(max_length=16)
    quantity: int | None = Field(default=None, ge=0, le=MAX_QUANTITY)
    delta: int | None = Field(default=None, ge=-MAX_QUANTITY, le=MAX_QUANTITY)


class CardMove(BaseModel):
    oracle_id: str
    source: str = Field(max_length=16)
    target: str = Field(max_length=16)


class DeckImport(BaseModel):
    content: str = Field(max_length=1_000_000)
    replace: bool = False
    apply: bool = False


class DeckImportResult(BaseModel):
    applied: bool
    cards: int
    unmatched: list[str]


def _rejected(rejected: DeckRejected) -> HTTPException:
    return HTTPException(status_code=404 if rejected.args[0].endswith("notFound") else 400, detail=str(rejected))


def own_or_404(session, user_id: int, deck_id: int) -> Deck:
    """The user's deck, else 404 as for a missing one."""
    try:
        return own_deck(session, user_id, deck_id)
    except DeckRejected as rejected:
        raise _rejected(rejected)


def deck_detail(session, deck: Deck) -> DeckDetail:
    """Everything the deck page shows."""
    rows = deck_lines(session, deck)
    covered = ownership(session, deck, {card.oracle_id for _, card in rows})
    printed: dict[str, list[str]] = {}
    for oracle_id, name in session.execute(
            select(Printing.oracle_id, Printing.printed_name).distinct()
            .where(Printing.oracle_id.in_({card.oracle_id for _, card in rows}), Printing.printed_name.is_not(None))
            .order_by(Printing.oracle_id, Printing.printed_name)):
        printed.setdefault(oracle_id, []).append(name)
    cards = [DeckCardView(
        card=CardSummary.of(card), board=line.board, quantity=line.quantity,
        ownership=OwnershipView(status=covered[card.oracle_id].status, owned=covered[card.oracle_id].owned,
                                other_decks=covered[card.oracle_id].other_decks,
                                locations=covered[card.oracle_id].locations),
        printed_names=printed.get(card.oracle_id, []),
    ) for line, card in rows]
    lines = rule_lines(rows)
    issues = [IssueView(code=issue.code, params=issue.params) for issue in check_deck(deck.format, lines)]
    fits = [FormatFit(format=name, issues=[IssueView(code=issue.code, params=issue.params) for issue in found])
            for name, found in other_formats(deck.format, lines)] if issues else []
    return DeckDetail(id=deck.id, name=deck.name, format=deck.format, description=deck.description,
                      mechanics=deck.mechanics, cards=cards, issues=issues, updated_at=deck.updated_at,
                      other_formats=fits)


@router.get("/decks")
def list_decks(user: CurrentUser, session: DatabaseSession) -> list[DeckSummary]:
    """The user's decks, most recently changed first, with their size and commanders."""
    decks = session.scalars(select(Deck).where(Deck.user_id == user.id).order_by(Deck.updated_at.desc())).all()
    sizes = dict(session.execute(
        select(DeckCard.deck_id, func.sum(DeckCard.quantity))
        .where(DeckCard.deck_id.in_([deck.id for deck in decks]), DeckCard.board.in_(("commander", "main")))
        .group_by(DeckCard.deck_id)).all()) if decks else {}
    commanders: dict[int, list[CardSummary]] = {}
    if decks:
        for deck_id, card in session.execute(
                select(DeckCard.deck_id, Card).join(Card, Card.oracle_id == DeckCard.oracle_id)
                .where(DeckCard.deck_id.in_([deck.id for deck in decks]), DeckCard.board == "commander")
                .order_by(Card.name)):
            commanders.setdefault(deck_id, []).append(CardSummary.of(card))
    return [DeckSummary(id=deck.id, name=deck.name, format=deck.format, cards=int(sizes.get(deck.id, 0)),
                        commanders=commanders.get(deck.id, []), updated_at=deck.updated_at) for deck in decks]


@router.post("/decks", status_code=201)
def create_deck(new: NewDeck, user: CurrentUser, session: DatabaseSession) -> DeckDetail:
    """Creates an empty deck."""
    try:
        deck = Deck(user_id=user.id, name=new.name, format=check_format(new.format), description="", mechanics=[])
    except DeckRejected as rejected:
        raise _rejected(rejected)
    session.add(deck)
    session.flush()
    return deck_detail(session, deck)


@router.get("/decks/{deck_id}")
def get_deck(deck_id: int, user: CurrentUser, session: DatabaseSession) -> DeckDetail:
    """One deck with its cards, ownership and rule issues."""
    return deck_detail(session, own_or_404(session, user.id, deck_id))


@router.patch("/decks/{deck_id}")
def change_deck(deck_id: int, change: DeckChange, user: CurrentUser, session: DatabaseSession) -> DeckDetail:
    """Changes name, format, description or mechanics; at most MAX_MECHANICS mechanic tags of the catalogue."""
    deck = own_or_404(session, user.id, deck_id)
    try:
        if change.format is not None:
            deck.format = check_format(change.format)
    except DeckRejected as rejected:
        raise _rejected(rejected)
    if change.mechanics is not None:
        if any(name not in BY_NAME or BY_NAME[name].kind != TagKind.MECHANIC for name in change.mechanics):
            raise HTTPException(status_code=400, detail="deck.mechanic")
        deck.mechanics = list(dict.fromkeys(change.mechanics))
    if change.name is not None:
        deck.name = change.name
    if change.description is not None:
        deck.description = change.description
    touch(deck)
    session.flush()
    return deck_detail(session, deck)


@router.delete("/decks/{deck_id}", status_code=204)
def delete_deck(deck_id: int, user: CurrentUser, session: DatabaseSession) -> None:
    """Deletes a deck; the cards stay in the collection."""
    session.delete(own_or_404(session, user.id, deck_id))


@router.put("/decks/{deck_id}/cards")
def set_deck_card(deck_id: int, change: CardChange, user: CurrentUser, session: DatabaseSession) -> DeckDetail:
    """Sets (`quantity`) or changes (`delta`) how many copies of a card a board of the deck holds; at 0 it leaves the board."""
    deck = own_or_404(session, user.id, deck_id)
    oracle_id = as_uuid(change.oracle_id)
    if oracle_id is None:
        raise HTTPException(status_code=404, detail="card.notFound")
    if (change.quantity is None) == (change.delta is None):
        raise HTTPException(status_code=400, detail="deck.quantity")
    try:
        if change.delta is not None:
            change_card(session, deck, oracle_id, change.board, change.delta)
        else:
            set_card(session, deck, oracle_id, change.board, change.quantity)
    except DeckRejected as rejected:
        raise _rejected(rejected)
    session.flush()
    return deck_detail(session, deck)


@router.post("/decks/{deck_id}/cards/move")
def move_deck_card(deck_id: int, move: CardMove, user: CurrentUser, session: DatabaseSession) -> DeckDetail:
    """Moves all copies of a card to another board in one step."""
    deck = own_or_404(session, user.id, deck_id)
    oracle_id = as_uuid(move.oracle_id)
    if oracle_id is None:
        raise HTTPException(status_code=404, detail="card.notFound")
    try:
        move_card(session, deck, oracle_id, move.source, move.target)
    except DeckRejected as rejected:
        raise _rejected(rejected)
    session.flush()
    session.expire_all()
    return deck_detail(session, deck)


class ScanSource(BaseModel):
    location_id: int | None = None
    printing_id: str | None = None
    foil: bool = False


class DeckScanUndo(BaseModel):
    entry_id: int
    source: ScanSource | None = None


class DeckScanPick(BaseModel):
    oracle_id: str
    printing_id: str | None = None
    from_stock: bool = True
    foil: bool = False
    capture_id: str | None = None


class DeckScanResult(BaseModel):
    entry_id: int
    quantity: int
    set_code: str | None
    source: ScanSource | None


@router.post("/decks/{deck_id}/scan", status_code=201)
def scan_into_deck_route(deck_id: int, pick: DeckScanPick, user: CurrentUser, session: DatabaseSession) -> DeckScanResult:
    """
    Puts a card picked from the scan's review list into the deck as a scan would (see
    `scan_into_deck`): onto the main board and to the deck's location, taken from the stock if wanted.
    """
    deck = own_or_404(session, user.id, deck_id)
    card = session.get(Card, parse_uuid(pick.oracle_id))
    if card is None:
        raise HTTPException(status_code=404, detail="card.notFound")
    printing = session.get(Printing, as_uuid(pick.printing_id)) if pick.printing_id and as_uuid(pick.printing_id) else None
    if pick.printing_id and (printing is None or printing.oracle_id != card.oracle_id):
        raise HTTPException(status_code=400, detail="collection.printing")
    try:
        if pick.capture_id:
            open_capture(session, user.id, pick.capture_id)
        scanned = scan_into_deck(session, user.id, deck, card.oracle_id, printing.scryfall_id if printing else None,
                                 pick.from_stock, pick.foil)
        if pick.capture_id:
            label_capture(session, user.id, pick.capture_id, card.oracle_id, printing_id=scanned.entry.printing_id,
                          foil=scanned.entry.foil, entry_id=scanned.entry.id, deck_id=deck.id)
    except CaptureRejected as rejected:
        raise HTTPException(status_code=404 if str(rejected).endswith("notFound") else 409, detail=str(rejected))
    except DeckRejected as rejected:
        raise _rejected(rejected)
    except CollectionRejected as rejected:
        raise HTTPException(status_code=404 if str(rejected).endswith("notFound") else 400, detail=str(rejected))
    booked = session.get(Printing, scanned.entry.printing_id) if scanned.entry.printing_id else None
    source = scanned.source
    return DeckScanResult(entry_id=scanned.entry.id, quantity=scanned.entry.quantity,
                          set_code=booked.set_code if booked else None,
                          source=ScanSource(location_id=source.location_id, printing_id=source.printing_id,
                                            foil=source.foil) if source else None)


@router.post("/decks/{deck_id}/scan-undo", status_code=204)
def undo_deck_scan_route(deck_id: int, undo: DeckScanUndo, user: CurrentUser, session: DatabaseSession) -> None:
    """Takes back one card scanned into the deck: one copy less in the deck and at its location, the copy back where it came from."""
    source = Source(undo.source.location_id, as_uuid(undo.source.printing_id) if undo.source.printing_id else None,
                    undo.source.foil) if undo.source else None
    try:
        undo_deck_scan(session, user.id, deck_id, undo.entry_id, source)
    except DeckRejected as rejected:
        raise _rejected(rejected)
    except CollectionRejected as rejected:
        raise HTTPException(status_code=404 if str(rejected).endswith("notFound") else 400, detail=str(rejected))


@router.post("/decks/{deck_id}/import")
def import_deck_list(deck_id: int, body: DeckImport, user: CurrentUser, session: DatabaseSession) -> DeckImportResult:
    """
    Reads a deck list (text with sections such as `Commander` and `Sideboard`, or CSV) and returns
    what it found; with `apply` the cards go onto their boards, after emptying the deck with `replace`.
    """
    deck = own_or_404(session, user.id, deck_id)
    try:
        parsed = CardMatcher(session).match(parse_list(body.content))
    except ValueError as invalid:
        raise HTTPException(status_code=400, detail=str(invalid))
    cards = sum(line.quantity for line in parsed.matched)
    if body.apply:
        add_lines(session, deck, parsed.matched, body.replace)
    return DeckImportResult(applied=body.apply, cards=cards, unmatched=parsed.unmatched)


@router.get("/decks/{deck_id}/export", response_class=PlainTextResponse)
def export_deck(deck_id: int, user: CurrentUser, session: DatabaseSession) -> str:
    """The deck as a text list with sections."""
    return export_text(deck_lines(session, own_or_404(session, user.id, deck_id)))


class CheckView(BaseModel):
    code: str
    status: str
    params: dict
    suggestions: list[CardSummary]


class AnalysisView(BaseModel):
    """The numbers of a deck and its checks against the targets, with cards from the collection that would help."""

    curve: dict[int, int]
    average_mana_value: float
    lands: int
    spells: int
    roles: dict[str, int]
    sources: dict[str, int]
    pips: dict[str, int]
    synergy: float | None
    checks: list[CheckView]


def _ownership_check(session, deck: Deck, rows) -> Check:
    """
    How the collection covers the deck, from the same counts the card list shows: bad while cards
    are missing, a warning while some are planned for other decks too. Basic lands count as always
    at hand, since hardly anyone records them.
    """
    covered = ownership(session, deck, {card.oracle_id for line, card in rows
                                        if line.board != "maybe" and not is_basic_land(card)})
    statuses = [item.status for item in covered.values()]
    missing = sum(1 for status in statuses if status in ("missing", "partial"))
    shared = statuses.count("shared")
    status = "bad" if missing else ("warn" if shared else "ok")
    return Check("analysis.ownership", status, {"missing": missing, "shared": shared})


@router.get("/decks/{deck_id}/analysis")
def analyse_deck(deck_id: int, user: CurrentUser, session: DatabaseSession) -> AnalysisView:
    """
    Analyses the deck; every check that is not fine and names a role or mechanic comes with up to
    six cards from the user's collection with free copies that would help.
    """
    deck = own_or_404(session, user.id, deck_id)
    rows = deck_lines(session, deck)
    oracle_ids = {card.oracle_id for _, card in rows}
    tags: dict[str, set[str]] = {}
    for oracle_id, tag in session.execute(select(CardTag.oracle_id, CardTag.tag).where(CardTag.oracle_id.in_(oracle_ids))):
        tags.setdefault(oracle_id, set()).add(tag)
    result = analyse(deck.format, rule_lines(rows), tags, deck.mechanics, TARGETS)
    colors = deck_colors(deck, [card for _, card in rows], [card for line, card in rows if line.board == "commander"])
    checks = []
    for check in [*result.checks, _ownership_check(session, deck, rows)]:
        found = suggest(session, deck, check.tags, colors) if check.tags and check.status != "ok" else []
        checks.append(CheckView(code=check.code, status=check.status, params=check.params,
                                suggestions=[CardSummary.of(card) for card in found]))
    return AnalysisView(curve=result.curve, average_mana_value=result.average_mana_value, lands=result.lands,
                        spells=result.spells, roles=result.roles, sources=result.sources, pips=result.pips,
                        synergy=result.synergy, checks=checks)


class ComboCardView(BaseModel):
    oracle_id: str | None
    name: str
    owned: int = 0


class ComboView(BaseModel):
    id: str
    cards: list[ComboCardView]
    results: list[str]
    description: str
    link: str
    missing: list[ComboCardView]


class CombosView(BaseModel):
    available: bool
    included: list[ComboView]
    almost: list[ComboView]


@router.get("/decks/{deck_id}/combos")
def deck_combos(deck_id: int, request: Request, user: CurrentUser, session: DatabaseSession) -> CombosView:
    """
    The combos the deck holds and those it lacks one card for, from Commander Spellbook; each
    missing card says how many copies the user's collection holds. `available` is false while
    combos are switched off or Commander Spellbook cannot answer.
    """
    deck = own_or_404(session, user.id, deck_id)
    finder: ComboFinder | None = getattr(request.app.state, "combo_finder", None)
    if finder is None:
        return CombosView(available=False, included=[], almost=[])
    rows = deck_lines(session, deck)
    commanders = [ComboCard(card.oracle_id, card.name) for line, card in rows if line.board == "commander"]
    main = [ComboCard(card.oracle_id, card.name) for line, card in rows if line.board == "main"]
    try:
        report = finder.find(commanders, main)
    except ComboError:
        return CombosView(available=False, included=[], almost=[])
    wanted = {card.oracle_id for combo in report.almost for card in combo.missing if card.oracle_id}
    owned = dict(session.execute(
        select(CollectionEntry.oracle_id, func.sum(CollectionEntry.quantity))
        .where(CollectionEntry.user_id == user.id, CollectionEntry.oracle_id.in_(wanted))
        .group_by(CollectionEntry.oracle_id)).all()) if wanted else {}

    def view(combo: Combo) -> ComboView:
        def card(entry: ComboCard) -> ComboCardView:
            return ComboCardView(oracle_id=entry.oracle_id, name=entry.name, owned=int(owned.get(entry.oracle_id, 0)))
        return ComboView(id=combo.id, cards=[card(entry) for entry in combo.cards], results=combo.results,
                         description=combo.description, link=combo.link, missing=[card(entry) for entry in combo.missing])

    return CombosView(available=True, included=[view(combo) for combo in report.included],
                      almost=[view(combo) for combo in report.almost])


class TogetherView(BaseModel):
    card: CardSummary
    score: float
    decks: int
    owned: int


@router.get("/decks/{deck_id}/together")
def deck_together(deck_id: int, user: CurrentUser, session: DatabaseSession) -> list[TogetherView]:
    """Cards the user's other decks often play together with this deck's cards, best first (see `played_together`)."""
    deck = own_or_404(session, user.id, deck_id)
    return [TogetherView(card=CardSummary.of(entry.card), score=entry.score, decks=entry.decks, owned=entry.owned)
            for entry in played_together(session, deck)]
