import gzip
import json
from collections.abc import Collection, Iterable, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from itertools import islice
from pathlib import Path

import ijson
from sqlalchemy import and_, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from db.cards import Card, Printing
from db.collection import CollectionEntry
from db.decks import DeckCard

SKIPPED_LAYOUTS = frozenset({"emblem", "art_series", "planar", "scheme", "vanguard", "augment", "host"})
TOKEN_LAYOUTS = frozenset({"token", "double_faced_token"})
BATCH = 1000
MIN_SHARE = 0.9


class ImplausibleImport(RuntimeError):
    """An import holds far fewer rows than the table, which points at a broken file rather than at removed cards."""


NO_SCAN = {"missing", "placeholder"}


def _check_plausible(session: Session, table, imported: int, min_share: float, where=None) -> None:
    """
    Refuses an import that holds nothing or less than `min_share` of the rows already there (those
    matching `where`, if given), before anything is deleted.
    """
    query = select(func.count()).select_from(table)
    existing = session.scalar(query.where(where) if where is not None else query)
    if imported == 0 or imported < existing * min_share:
        raise ImplausibleImport(f"{table.name}: {imported} rows imported, {existing} present")


def _oracle_id(card: dict) -> str | None:
    return card.get("oracle_id") or (card.get("card_faces") or [{}])[0].get("oracle_id")


def _faces(card: dict) -> list[dict]:
    return card.get("card_faces") or [card]


def _joined(card: dict, field: str, separator: str) -> str:
    if card.get(field):
        return card[field]
    return separator.join(face.get(field, "") for face in _faces(card) if face.get(field))


def _image(card: dict, size: str) -> str | None:
    """The image of the size, None where Scryfall has no scan of this printing and serves a stand-in."""
    if card.get("image_status") in NO_SCAN:
        return None
    images = card.get("image_uris") or (_faces(card)[0].get("image_uris") or {})
    return images.get(size)


def _colors(card: dict) -> list[str]:
    if card.get("colors") is not None:
        return list(card["colors"])
    return sorted({color for face in _faces(card) for color in face.get("colors", [])})


def _is_card_object(card: dict) -> bool:
    return card.get("layout") not in SKIPPED_LAYOUTS and _oracle_id(card) is not None


def is_playable(card: dict) -> bool:
    """
    Whether the oracle entry is a card to import: with an oracle id of its own (reversible cards
    borrow those of their faces), not an emblem or art card, and either a token (Treasure and the
    like, to collect and scan; no format allows them, so decks, the builder and suggestions leave
    them out) or part of at least one format, if only as banned. Playtest, tutorial and joke cards
    are in none.
    """
    if not _is_card_object(card) or not card.get("oracle_id"):
        return False
    if card.get("layout") in TOKEN_LAYOUTS:
        return True
    return any(status != "not_legal" for status in card.get("legalities", {}).values())


def card_row(card: dict, now: datetime) -> dict:
    """The `card` row of an oracle card from Scryfall's bulk data."""
    return {
        "oracle_id": _oracle_id(card),
        "name": card["name"],
        "layout": card.get("layout", "normal"),
        "mana_cost": _joined(card, "mana_cost", " // "),
        "mana_value": float(card.get("cmc") or 0),
        "type_line": card.get("type_line") or _joined(card, "type_line", " // "),
        "oracle_text": _joined(card, "oracle_text", "\n//\n"),
        "colors": _colors(card),
        "color_identity": list(card.get("color_identity", [])),
        "keywords": list(card.get("keywords", [])),
        "produced_mana": [mana for mana in card.get("produced_mana", []) if len(mana) == 1],
        "legalities": dict(card.get("legalities", {})),
        "edhrec_rank": card.get("edhrec_rank"),
        "image_normal": _image(card, "normal"),
        "image_art_crop": _image(card, "art_crop"),
        "updated_at": now,
    }


def _printed_name(card: dict) -> str | None:
    """The name printed on a non-English printing, faces joined like the card's name; None for English."""
    if card.get("lang", "en") == "en":
        return None
    if card.get("printed_name"):
        return card["printed_name"]
    names = [face.get("printed_name") or face.get("name", "") for face in card.get("card_faces", [])]
    return " // ".join(names) if any(names) else None


def printing_row(card: dict, now: datetime) -> dict:
    """The `printing` row of one printing from Scryfall's bulk data."""
    released = card.get("released_at")
    return {
        "scryfall_id": card["id"],
        "oracle_id": _oracle_id(card),
        "set_code": card.get("set", ""),
        "set_name": card.get("set_name", ""),
        "collector_number": card.get("collector_number", ""),
        "lang": card.get("lang", "en"),
        "printed_name": _printed_name(card),
        "released_at": date.fromisoformat(released) if released else None,
        "image_normal": _image(card, "normal"),
        "image_art_crop": _image(card, "art_crop"),
        **_prices(card),
        "rarity": str(card["rarity"])[:16] if card.get("rarity") else None,
        "finishes": [str(finish)[:16] for finish in card.get("finishes") or ()],
        "updated_at": now,
    }


def _prices(card: dict) -> dict:
    """The printing's prices from Scryfall (EUR from Cardmarket, USD from TCGplayer), None where there is none."""
    prices = card.get("prices") or {}
    return {f"price_{key}": _decimal(prices.get(key)) for key in ("eur", "eur_foil", "usd", "usd_foil")}


def _decimal(value) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def read_bulk(path: Path) -> Iterator[dict]:
    """
    The entries of a Scryfall bulk file, one at a time, without loading the whole file: gzipped JSON
    lines (`.jsonl.gz`) or a JSON array.
    """
    if path.name.endswith(".jsonl.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as lines:
            for line in lines:
                if line.strip():
                    yield json.loads(line)
        return
    with path.open("rb") as file:
        yield from ijson.items(file, "item", use_float=True)


def unreferenced():
    """The condition that no collection and no deck holds the card, so deleting it loses nobody's data."""
    return and_(~exists().where(CollectionEntry.oracle_id == Card.oracle_id),
                ~exists().where(DeckCard.oracle_id == Card.oracle_id))


def _batches(rows: Iterable[dict]) -> Iterator[list[dict]]:
    iterator = iter(rows)
    while batch := list(islice(iterator, BATCH)):
        yield batch


def _upsert(session: Session, table, rows: Iterable[dict], key: str) -> int:
    """Upserts in batches; a key twice in one batch keeps its last row, since Postgres refuses to update a row twice in one statement."""
    count = 0
    for batch in _batches(rows):
        batch = list({row[key]: row for row in batch}.values())
        statement = insert(table).values(batch)
        updates = {column: statement.excluded[column] for column in batch[0] if column != key}
        session.execute(statement.on_conflict_do_update(index_elements=[key], set_=updates))
        count += len(batch)
    return count


def import_cards(session: Session, entries: Iterable[dict], min_share: float = MIN_SHARE) -> int:
    """
    Inserts or updates every playable oracle card and returns how many there were. Cards of earlier
    imports that this one no longer contains are deleted with their printings and tags, unless the
    import is implausibly small (`ImplausibleImport`, which rolls the whole import back) or someone
    owns the card: a card in a collection stays, with its last known data.
    """
    now = datetime.now(UTC)
    count = _upsert(session, Card.__table__, (card_row(entry, now) for entry in entries if is_playable(entry)),
                    "oracle_id")
    _check_plausible(session, Card.__table__, count, min_share)
    session.execute(delete(Card).where(Card.updated_at < now, unreferenced()))
    return count


def _twin_prices(session: Session) -> None:
    """Gives non-English printings without any price the prices of their English twin."""
    twin = aliased(Printing)
    columns = ("price_eur", "price_eur_foil", "price_usd", "price_usd_foil")
    session.execute(
        update(Printing)
        .where(Printing.lang != "en", *(getattr(Printing, column).is_(None) for column in columns),
               twin.lang == "en", twin.oracle_id == Printing.oracle_id, twin.set_code == Printing.set_code,
               twin.collector_number == Printing.collector_number)
        .values({column: getattr(twin, column) for column in columns}))


def import_printings(session: Session, entries: Iterable[dict], min_share: float = MIN_SHARE,
                     languages: Collection[str] = ("en",)) -> int:
    """
    Inserts or updates every paper printing of a known card and returns how many there were.
    Digital-only printings are left out, since nobody scans them; printings of cards the oracle
    import skipped are left out through `known`. Printings this import no longer contains are
    deleted unless a collection names them, and with them cards left without any paper printing,
    such as Arena-only cards, unless someone owns them. Keeping named printings also keeps the
    collection's slots unique, which clearing their printing could break. A printing in another
    language without prices takes those of its English twin (same set and number), since
    Scryfall prices English printings only; each card takes the cheapest EUR price of its printings. Both deletions wait for a
    plausible import, as for cards; the import is measured against the printings present in its
    `languages`, so dropping a language removes that language's printings instead of failing.
    """
    now = datetime.now(UTC)
    known = set(session.scalars(select(Card.oracle_id)))
    rows = (printing_row(entry, now) for entry in entries
            if _is_card_object(entry) and "paper" in entry.get("games", ["paper"]) and _oracle_id(entry) in known)
    count = _upsert(session, Printing.__table__, rows, "scryfall_id")
    _check_plausible(session, Printing.__table__, count, min_share, Printing.lang.in_(list(languages)))
    _twin_prices(session)
    cheapest = select(func.min(Printing.price_eur)).where(Printing.oracle_id == Card.oracle_id).scalar_subquery()
    session.execute(update(Card).values(price_eur=cheapest))
    session.execute(delete(Printing).where(
        Printing.updated_at < now, ~exists().where(CollectionEntry.printing_id == Printing.scryfall_id)))
    session.execute(delete(Card).where(~exists().where(Printing.oracle_id == Card.oracle_id), unreferenced()))
    return count
