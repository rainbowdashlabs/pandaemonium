import re
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Select, and_, case, exists, func, literal, or_, select, true, union
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.types import String

from db.cards import Card, CardTag, Printing
from services.card_import import TOKEN_LAYOUTS
from services.ids import as_uuid
from services.name_folding import fold
from services.tag_catalogue import BY_NAME, CATALOGUE, TagKind
from web.auth import CurrentUser, DatabaseSession

router = APIRouter(tags=["cards"])

COLORS = "WUBRG"


class CardSummary(BaseModel):
    """A card in a list."""

    oracle_id: str
    name: str
    mana_cost: str
    mana_value: float
    type_line: str
    color_identity: list[str]
    image_normal: str | None
    image_art_crop: str | None
    price_eur: float | None = None
    printed_name: str | None = None

    @classmethod
    def of(cls, card: Card) -> "CardSummary":
        return cls(oracle_id=card.oracle_id, name=card.name, mana_cost=card.mana_cost, mana_value=card.mana_value,
                   type_line=card.type_line, color_identity=card.color_identity, image_normal=card.image_normal,
                   image_art_crop=card.image_art_crop,
                   price_eur=float(card.price_eur) if card.price_eur is not None else None)


class PrintingView(BaseModel):
    scryfall_id: str
    set_code: str
    set_name: str
    collector_number: str
    image_normal: str | None
    lang: str
    printed_name: str | None
    price_eur: float | None = None
    price_eur_foil: float | None = None
    price_usd: float | None = None
    price_usd_foil: float | None = None


class CardDetail(CardSummary):
    """A card with everything the detail view shows."""

    oracle_text: str
    keywords: list[str]
    legalities: dict[str, str]
    edhrec_rank: int | None
    tags: list[str]
    printings: list[PrintingView]


class CardPage(BaseModel):
    total: int
    cards: list[CardSummary]


class TagView(BaseModel):
    name: str
    kind: TagKind
    cards: int


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


PRINTED_NAME_MIN = 3


def _price_fields(printing: Printing) -> dict[str, float | None]:
    return {name: float(value) if value is not None else None
            for name in ("price_eur", "price_eur_foil", "price_usd", "price_usd_foil")
            for value in [getattr(printing, name)]}


def search_words(text: str) -> list[str]:
    """The folded words of a search text (see `fold`), each as a LIKE pattern part with `%` and `_` matching themselves."""
    return [_escape_like(word) for word in fold(text).split()]


def _holds_all(column, words: list[str]):
    """Whether the folded column contains every word, in any order."""
    folded = func.fold_name(column)
    return and_(*(folded.like(f"%{word}%", escape="\\") for word in words))


def _word_start(word: str) -> str:
    """A regular expression for the word at the start of a word of a name."""
    return f"(^|[^[:alnum:]]){re.escape(word.replace(chr(92), ''))}"


def _words_begin(column, words: list[str]):
    """Whether every word begins a word of the folded column."""
    folded = func.fold_name(column)
    return and_(*(folded.regexp_match(_word_start(word)) for word in words))


def _words_begin_in_order(column, words: list[str]):
    """Whether the words begin words of the folded column in the order they were typed."""
    return func.fold_name(column).regexp_match(".*".join(_word_start(word) for word in words))


def name_condition(text: str):
    """
    Cards whose name, or the printed name of one of their printings (a German card's name, say),
    holds every word of the text, in any order and folded (case, umlauts and accents; see
    `fold`): `unge hun` finds "Ungezähmter Hunger". `%` and `_` match themselves. Printed names are
    searched once a word has PRINTED_NAME_MIN characters, where the trigram index helps; both
    lookups go through the folded-name indexes, then the cards are taken by id.
    """
    words = search_words(text)
    if not words:
        return true()
    english = select(Card.oracle_id).where(_holds_all(Card.name, words))
    if max(len(word) for word in words) < PRINTED_NAME_MIN:
        return Card.oracle_id.in_(english)
    return Card.oracle_id.in_(union(english, select(Printing.oracle_id).where(_holds_all(Printing.printed_name, words))))


def tag_condition(tag: str):
    """Cards carrying the tag."""
    return Card.oracle_id.in_(select(CardTag.oracle_id).where(CardTag.tag == tag))


def identity_condition(identity: str):
    """Cards whose colour identity lies within the letters of WUBRG given; `C` alone means colourless."""
    allowed = sorted({letter for letter in identity.upper() if letter in COLORS})
    return Card.color_identity.contained_by(literal(allowed, ARRAY(String(1))))


def card_search(text: str, tag: str | None, identity: str | None, playable: bool = False) -> Select:
    """
    The cards whose name contains `text`, that carry `tag` and whose colour identity lies within
    `identity` (letters of WUBRG; `C` for colourless only; empty for no filter), ordered exact match
    first, then names starting with the text, then names whose words begin with the searched
    words in the order typed, then in any order, then the rest, each alphabetically; a printed
    name (a German one, say) ranks like the English name. Names compare folded (see `name_condition`). `playable` leaves out tokens, for searches that add cards to decks.
    """
    statement = select(Card)
    if playable:
        statement = statement.where(Card.layout.not_in(TOKEN_LAYOUTS))
    text = text.strip()
    if text:
        statement = statement.where(name_condition(text))
    if tag:
        statement = statement.where(tag_condition(tag))
    if identity:
        statement = statement.where(identity_condition(identity))
    words = search_words(text)
    if not words:
        return statement.order_by(Card.name)
    needle = " ".join(fold(text).split())
    folded, printed = func.fold_name(Card.name), func.fold_name(Printing.printed_name)
    starts = f"{_escape_like(needle)}%"
    tiers = [(folded == needle, 0), (folded.like(starts, escape="\\"), 1),
             (_words_begin_in_order(Card.name, words), 2), (_words_begin(Card.name, words), 3)]
    if max(len(word) for word in words) >= PRINTED_NAME_MIN:
        printing_of_card = Printing.oracle_id == Card.oracle_id
        tiers += [(exists().where(printing_of_card, printed == needle), 0),
                  (exists().where(printing_of_card, printed.like(starts, escape="\\")), 1),
                  (exists().where(printing_of_card, _words_begin_in_order(Printing.printed_name, words)), 2),
                  (exists().where(printing_of_card, _words_begin(Printing.printed_name, words)), 3)]
    return statement.order_by(case(*sorted(tiers, key=lambda tier: tier[1]), else_=4), Card.name)


@router.get("/cards")
def search_cards(
        _: CurrentUser, session: DatabaseSession,
        q: Annotated[str, Query(max_length=200)] = "",
        tag: Annotated[str | None, Query(max_length=48)] = None,
        identity: Annotated[str | None, Query(max_length=5, pattern="^[WUBRGCwubrgc]*$")] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
        playable: bool = False,
) -> CardPage:
    """
    Searches the cards by name, tag and colour identity, a page at a time. A card found by a
    printed name (a German one, say) rather than its English name carries that name in `printed_name`.
    """
    statement = card_search(q, tag, identity, playable)
    total = session.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    cards = session.scalars(statement.limit(limit).offset(offset)).all()
    printed = matched_printed_names(session, q, cards)
    return CardPage(total=total, cards=[CardSummary.of(card).model_copy(update={"printed_name": printed.get(card.oracle_id)})
                                        for card in cards])


def matched_printed_names(session, text: str, cards: list[Card]) -> dict[str, str]:
    """For the cards whose English name does not hold every searched word, the printed name of theirs that does."""
    words = search_words(text)
    unescaped = [word.replace("\\", "") for word in words]
    others = [card.oracle_id for card in cards if words and not all(word in fold(card.name) for word in unescaped)]
    if not words or max(len(word) for word in words) < PRINTED_NAME_MIN or not others:
        return {}
    rows = session.execute(select(Printing.oracle_id, Printing.printed_name)
                           .where(Printing.oracle_id.in_(others), _holds_all(Printing.printed_name, words))
                           .order_by(Printing.lang, Printing.printed_name)).all()
    found: dict[str, str] = {}
    for oracle_id, name in rows:
        found.setdefault(oracle_id, name)
    return found


@router.get("/cards/{oracle_id}")
def card_detail(oracle_id: str, _: CurrentUser, session: DatabaseSession) -> CardDetail:
    """One card with its tags and paper printings, newest first."""
    card = session.scalar(select(Card).where(Card.oracle_id == parse_uuid(oracle_id)))
    if card is None:
        raise HTTPException(status_code=404, detail="card.notFound")
    tags = session.scalars(select(CardTag.tag).where(CardTag.oracle_id == card.oracle_id).order_by(CardTag.tag)).all()
    printings = session.scalars(select(Printing).where(Printing.oracle_id == card.oracle_id)
                                .order_by(Printing.released_at.desc().nulls_last(), Printing.set_code,
                                          Printing.lang != "en", Printing.lang)).all()
    summary = CardSummary.of(card).model_dump()
    return CardDetail(
        **summary, oracle_text=card.oracle_text, keywords=card.keywords, legalities=card.legalities,
        edhrec_rank=card.edhrec_rank, tags=[tag for tag in tags if tag in BY_NAME],
        printings=[PrintingView(scryfall_id=printing.scryfall_id, set_code=printing.set_code,
                                set_name=printing.set_name, collector_number=printing.collector_number,
                                image_normal=printing.image_normal, lang=printing.lang,
                                printed_name=printing.printed_name, **_price_fields(printing)) for printing in printings],
    )


@router.get("/tags")
def list_tags(_: CurrentUser, session: DatabaseSession) -> list[TagView]:
    """The tag catalogue with how many cards carry each tag."""
    counts = dict(session.execute(select(CardTag.tag, func.count()).group_by(CardTag.tag)).all())
    return [TagView(name=definition.name, kind=definition.kind, cards=counts.get(definition.name, 0))
            for definition in CATALOGUE]


def parse_uuid(text: str) -> str:
    """The id in canonical form; anything that is no UUID cannot be a card, hence 404."""
    parsed = as_uuid(text)
    if parsed is None:
        raise HTTPException(status_code=404, detail="card.notFound")
    return parsed
