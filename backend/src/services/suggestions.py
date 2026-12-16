from sqlalchemy import Subquery, func, literal, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session
from sqlalchemy.types import String

from db.cards import Card, CardTag
from db.collection import CollectionEntry
from db.decks import Deck, DeckCard

COLORS = "WUBRG"


def deck_colors(deck: Deck, cards: list[Card], commanders: list[Card]) -> list[str]:
    """The colours suggestions may have: the commanders' identity in a commander deck, else the colours the deck's cards already use."""
    source = commanders if commanders else cards
    present = {color for card in source for color in card.color_identity}
    return [color for color in COLORS if color in present]


def free_cards(user_id: int) -> Subquery:
    """
    The user's cards with free copies: owned minus the copies all of the user's decks play outside
    the maybe board, as rows (oracle_id, free) with free > 0. It starts from the collection, so the
    work grows with the collection, not with the card data.
    """
    owned = (select(CollectionEntry.oracle_id, func.sum(CollectionEntry.quantity).label("owned"))
             .where(CollectionEntry.user_id == user_id).group_by(CollectionEntry.oracle_id).subquery())
    used = (select(DeckCard.oracle_id, func.sum(DeckCard.quantity).label("used"))
            .join(Deck, Deck.id == DeckCard.deck_id)
            .where(Deck.user_id == user_id, DeckCard.board != "maybe").group_by(DeckCard.oracle_id).subquery())
    free = (owned.c.owned - func.coalesce(used.c.used, 0)).label("free")
    return (select(owned.c.oracle_id, free).outerjoin(used, used.c.oracle_id == owned.c.oracle_id)
            .where(owned.c.owned - func.coalesce(used.c.used, 0) > 0).subquery())


def suggest(session: Session, deck: Deck, tags: tuple[str, ...], colors: list[str], limit: int = 6) -> list[Card]:
    """
    Cards from the user's collection with free copies that carry one of `tags`, fit the colours,
    are legal in the deck's format and are not on any board of the deck, the most played first
    (EDHREC rank).
    """
    free = free_cards(deck.user_id)
    in_deck = select(DeckCard.oracle_id).where(DeckCard.deck_id == deck.id)
    statement = (select(Card)
                 .join(free, free.c.oracle_id == Card.oracle_id)
                 .where(Card.oracle_id.in_(select(CardTag.oracle_id).where(CardTag.tag.in_(tags))),
                        Card.oracle_id.not_in(in_deck),
                        Card.color_identity.contained_by(literal(colors, ARRAY(String(1)))),
                        Card.legalities[deck.format].astext.in_(("legal", "restricted")))
                 .order_by(Card.edhrec_rank.asc().nulls_last(), Card.name)
                 .limit(limit))
    return list(session.scalars(statement))
