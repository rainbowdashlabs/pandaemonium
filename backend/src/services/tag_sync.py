import logging

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.cards import Card, CardTag
from services.scryfall import Scryfall, ScryfallError
from services.card_import import TOKEN_LAYOUTS
from services.tag_catalogue import CATALOGUE, TagDefinition

logger = logging.getLogger(__name__)


def sync_tag(session: Session, scryfall: Scryfall, definition: TagDefinition, known: set[str]) -> int:
    """Replaces the cards of one tag with the current results of its search; returns how many cards carry it."""
    oracle_ids = {oracle_id for oracle_id in scryfall.search_oracle_ids(definition.query) if oracle_id in known}
    still_known = set(session.scalars(select(Card.oracle_id).where(Card.oracle_id.in_(oracle_ids)))) if oracle_ids else set()
    session.execute(delete(CardTag).where(CardTag.tag == definition.name))
    rows = [{"oracle_id": oracle_id, "tag": definition.name} for oracle_id in sorted(still_known)]
    for start in range(0, len(rows), 5000):
        session.execute(insert(CardTag).values(rows[start:start + 5000]).on_conflict_do_nothing())
    return len(rows)


def sync_tags(session_factory, scryfall: Scryfall) -> dict[str, int]:
    """
    Syncs every tag of the catalogue, each in its own transaction: a failing search keeps the old
    cards of its tag, the other tags are synced anyway, and the run fails at the end naming the
    failed tags. Tokens get no tags: tags serve deck building, where tokens have no place. Tags no longer in the catalogue are removed. Returns the number of cards per tag.
    """
    with session_factory() as session:
        known = set(session.scalars(select(Card.oracle_id).where(Card.layout.not_in(TOKEN_LAYOUTS))))
    counts = {}
    failed = []
    for definition in CATALOGUE:
        try:
            with session_factory.begin() as session:
                counts[definition.name] = sync_tag(session, scryfall, definition, known)
        except (ScryfallError, httpx.HTTPError):
            logger.exception("Syncing tag %s failed", definition.name)
            failed.append(definition.name)
    with session_factory.begin() as session:
        session.execute(delete(CardTag).where(CardTag.tag.not_in([definition.name for definition in CATALOGUE])))
    if failed:
        raise ScryfallError(f"Tags failed: {', '.join(failed)}")
    return counts
