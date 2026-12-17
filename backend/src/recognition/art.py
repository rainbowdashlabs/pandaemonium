from dataclasses import replace

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.cards import Printing, PrintingArtEmbedding
from recognition.embedding import Embedder
from recognition.results import Candidate

ART_TOP = 0.11
ART_BOTTOM = 0.56
ART_LEFT = 0.08
ART_RIGHT = 0.92
FULL_MARGIN = 0.04


def art_region(card: np.ndarray) -> np.ndarray:
    """The artwork of a straightened card image (portrait, the right way up): the picture box below the name line."""
    height, width = card.shape[:2]
    return card[int(height * ART_TOP):int(height * ART_BOTTOM), int(width * ART_LEFT):int(width * ART_RIGHT)]


def whole_picture(card: np.ndarray) -> np.ndarray:
    """Nearly the whole straightened card, the artwork of a full-art basic land."""
    height, width = card.shape[:2]
    return card[int(height * FULL_MARGIN):int(height * (1 - FULL_MARGIN)), int(width * FULL_MARGIN):int(width * (1 - FULL_MARGIN))]


def land_printings(session: Session, embedder: Embedder, cards: list[tuple[Candidate, np.ndarray]]) -> list[Candidate]:
    """
    For basic lands, each candidate in the printing whose artwork looks most like its card's: the
    whole card's image tells the many printings of a basic land apart badly, the artwork well. Both
    the regular picture box and nearly the whole card (a full-art land) are compared, the closer of
    the two counts; all of a frame's lands are embedded in one call. The printing keeps the
    candidate's language where the artwork has a twin in it (same set and number), else it is the
    English one, since for a basic land the artwork matters more. Other candidates, and lands
    without artwork embeddings, stay as they are.
    """
    lands = [index for index, (candidate, _) in enumerate(cards) if candidate.basic_land]
    if not lands:
        return [candidate for candidate, _ in cards]
    vectors = embedder.embed([crop for index in lands for crop in (art_region(cards[index][1]), whole_picture(cards[index][1]))])
    chosen = [candidate for candidate, _ in cards]
    for position, index in enumerate(lands):
        chosen[index] = _by_artwork(session, embedder.name, cards[index][0], vectors[2 * position], vectors[2 * position + 1])
    return chosen


def _by_artwork(session: Session, model: str, candidate: Candidate, box: list[float], whole: list[float]) -> Candidate:
    distance = func.least(PrintingArtEmbedding.embedding.cosine_distance(box),
                          PrintingArtEmbedding.embedding.cosine_distance(whole))
    english = session.scalar(
        select(Printing).join(PrintingArtEmbedding, PrintingArtEmbedding.scryfall_id == Printing.scryfall_id)
        .where(Printing.oracle_id == candidate.oracle_id, PrintingArtEmbedding.model == model)
        .order_by(distance).limit(1))
    if english is None:
        return candidate
    chosen = english
    if candidate.lang != english.lang:
        chosen = session.scalar(select(Printing).where(
            Printing.oracle_id == english.oracle_id, Printing.set_code == english.set_code,
            Printing.collector_number == english.collector_number, Printing.lang == candidate.lang)) or english
    return replace(candidate, printing_id=chosen.scryfall_id, set_code=chosen.set_code,
                   collector_number=chosen.collector_number, image_normal=chosen.image_normal,
                   printed_name=chosen.printed_name, lang=chosen.lang)
