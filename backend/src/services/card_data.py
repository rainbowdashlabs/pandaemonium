from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from db.cards import Card

from services.card_import import import_cards, import_printings, read_bulk
from services.scryfall import Scryfall


def _download(scryfall: Scryfall, kind: str, directory: Path) -> Path:
    """Downloads a bulk file under its kind, keeping the format suffix of its address."""
    uri = scryfall.bulk_download_uri(kind)
    suffix = ".jsonl.gz" if uri.endswith(".jsonl.gz") else ".json"
    return scryfall.download(uri, directory / f"{kind}{suffix}")


def sync_cards(session_factory: sessionmaker[Session], scryfall: Scryfall, directory: Path,
               languages: Sequence[str] = ("en",)) -> dict[str, int]:
    """
    Downloads Scryfall's oracle cards and printings into `directory` and imports them, the cards
    first, so every printing finds its card. English only reads the default printings; with further
    `languages` all printings are read, streamed, and only those in the languages kept, so cards in
    German can be recognised and found by their printed name. Both files are downloaded first and
    imported in one transaction, so searches never see cards without their printings. Returns how
    many cards and printings there were; cards dropped for lack of a paper printing do not count.
    """
    english_only = set(languages) <= {"en"}
    oracle = _download(scryfall, "oracle_cards", directory)
    printings_file = _download(scryfall, "default_cards" if english_only else "all_cards", directory)
    wanted = set(languages) | {"en"}
    with session_factory.begin() as session:
        import_cards(session, read_bulk(oracle))
        entries = read_bulk(printings_file)
        if not english_only:
            entries = (entry for entry in entries if entry.get("lang", "en") in wanted)
        printings = import_printings(session, entries, languages=wanted)
        cards = session.scalar(select(func.count()).select_from(Card))
    return {"cards": cards, "printings": printings}
