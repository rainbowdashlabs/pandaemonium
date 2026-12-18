from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.cards import Card
from db.collection import CollectionEntry
from db.decks import Deck, DeckCard
from services.deck_rules import is_basic_land
from services.suggestions import deck_colors

MIN_DECKS = 2
LIMIT = 12


@dataclass(frozen=True)
class Together:
    """A card the user's other decks often play next to this deck's cards: how strongly, in how many decks, and the copies the collection holds."""

    card: Card
    score: float
    decks: int
    owned: int


def _fits(card: Card, format_name: str, colors: set[str]) -> bool:
    """Whether the deck could take the card: legal in its format and within its colours."""
    return card.legalities.get(format_name) in ("legal", "restricted") and set(card.color_identity) <= colors


def played_together(session: Session, deck: Deck, limit: int = LIMIT) -> list[Together]:
    """
    Cards the user's own other decks play together with this deck's cards and this deck lacks.
    Each other deck counts with its overlap with this one (Jaccard over cards, maybe boards and
    basic lands left out), so decks built alike weigh more; a card needs MIN_DECKS such decks, must
    be legal in this deck's format and lie within its colours (the commanders' identity, else the
    colours its cards use, as for other suggestions).
    Only the user's decks count: other users' decks stay private.
    """
    rows = session.execute(
        select(DeckCard.deck_id, DeckCard.board, Card).join(Card, Card.oracle_id == DeckCard.oracle_id)
        .join(Deck, Deck.id == DeckCard.deck_id)
        .where(Deck.user_id == deck.user_id, DeckCard.board != "maybe")).all()
    own_cards = [card for deck_id, _, card in rows if deck_id == deck.id]
    colors = set(deck_colors(deck, own_cards, [card for deck_id, board, card in rows
                                                if deck_id == deck.id and board == "commander"]))
    cards: dict[str, Card] = {}
    by_deck: dict[int, set[str]] = defaultdict(set)
    for deck_id, _, card in rows:
        if is_basic_land(card):
            continue
        cards[card.oracle_id] = card
        by_deck[deck_id].add(card.oracle_id)
    mine = by_deck.pop(deck.id, set())
    if not mine:
        return []
    scores: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for other in by_deck.values():
        overlap = len(mine & other) / len(mine | other)
        if overlap == 0:
            continue
        for oracle_id in other - mine:
            scores[oracle_id] += overlap
            counts[oracle_id] += 1
    playable = {oracle_id for oracle_id in scores if _fits(cards[oracle_id], deck.format, colors)}
    chosen = sorted((oracle_id for oracle_id in playable if counts[oracle_id] >= MIN_DECKS),
                    key=lambda oracle_id: (-scores[oracle_id], cards[oracle_id].name))[:limit]
    owned = dict(session.execute(
        select(CollectionEntry.oracle_id, func.sum(CollectionEntry.quantity))
        .where(CollectionEntry.user_id == deck.user_id, CollectionEntry.oracle_id.in_(chosen))
        .group_by(CollectionEntry.oracle_id)).all()) if chosen else {}
    return [Together(cards[oracle_id], round(scores[oracle_id], 3), counts[oracle_id], int(owned.get(oracle_id, 0)))
            for oracle_id in chosen]
