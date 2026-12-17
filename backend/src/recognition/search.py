from dataclasses import dataclass

import cv2
import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from db.cards import Card, Printing, PrintingEmbedding
from recognition.detection import find_card, guide_crop
from recognition.embedding import Embedder
from recognition.sheet import find_sheet
from services.deck_rules import is_basic_type_line

NEIGHBOURS = 400
EDGE_SEARCH_WIDTH = 960
CARDS = 3


@dataclass(frozen=True)
class Candidate:
    """A card the image may show, with the most similar of its printings and that printing's printed name (a German name, say)."""

    oracle_id: str
    name: str
    similarity: float
    printing_id: str
    set_code: str
    collector_number: str
    image_normal: str | None
    type_line: str = ""
    printed_name: str | None = None

    @property
    def basic_land(self) -> bool:
        """Whether the card is a basic land, whose printing is always kept to show its artwork."""
        return is_basic_type_line(self.type_line)


@dataclass(frozen=True)
class Recognition:
    """
    What a frame shows: the card's corners in the frame if its edges were found, and up to three
    candidates, best first. `margin` is how much more similar the best card is than the second; a
    small margin marks an uncertain result.
    """

    corners: list[tuple[float, float]] | None
    candidates: list[Candidate]
    margin: float


def nearest_cards(session: Session, vector: list[float], model: str) -> tuple[list[Candidate], float]:
    """
    Up to CARDS cards whose printings look most like the vector, one entry per card with its most
    similar printing, best first, and the margin of the best one. The search walks NEIGHBOURS
    printings, so a card with dozens of printings does not crowd out the others; if it still does,
    the margin is taken against the least similar printing seen, a lower bound of the true margin.
    """
    session.execute(text(f"SET LOCAL hnsw.ef_search = {NEIGHBOURS}"))
    distance = PrintingEmbedding.embedding.cosine_distance(vector)
    rows = session.execute(
        select(Printing.scryfall_id, Printing.oracle_id, Printing.set_code, Printing.collector_number,
               Printing.image_normal, Card.name, Card.type_line, Printing.printed_name, distance)
        .select_from(PrintingEmbedding)
        .join(Printing, Printing.scryfall_id == PrintingEmbedding.scryfall_id)
        .join(Card, Card.oracle_id == Printing.oracle_id)
        .where(PrintingEmbedding.model == model)
        .order_by(distance).limit(NEIGHBOURS)).all()
    candidates: dict[str, Candidate] = {}
    for scryfall_id, oracle_id, set_code, number, image, name, type_line, printed_name, cosine_distance in rows:
        if oracle_id not in candidates:
            candidates[oracle_id] = Candidate(oracle_id=oracle_id, name=name, similarity=1 - float(cosine_distance),
                                              printing_id=scryfall_id, set_code=set_code, collector_number=number,
                                              image_normal=image, type_line=type_line, printed_name=printed_name)
            if len(candidates) == CARDS:
                break
    found = list(candidates.values())
    if not found:
        return [], 0.0
    second = found[1].similarity if len(found) > 1 else 1 - float(rows[-1][-1])
    return found, found[0].similarity - second


def recognise_image(session: Session, embedder: Embedder, image: np.ndarray,
                    corners: list[tuple[float, float]] | None) -> Recognition:
    """
    Looks up the most similar cards for a straightened card image and for it turned upside down,
    since a card may lie either way round; the way round whose best card is more similar wins.
    """
    return recognise_images(session, embedder, [(image, corners)])[0]


def recognise_images(session: Session, embedder: Embedder,
                     cards: list[tuple[np.ndarray, list[tuple[float, float]] | None]]) -> list[Recognition]:
    """`recognise_image` for several straightened card images, embedded in one batch."""
    if not cards:
        return []
    images = [turned for image, _ in cards for turned in (image, cv2.rotate(image, cv2.ROTATE_180))]
    vectors = embedder.embed(images)
    recognitions = []
    for index, (_, corners) in enumerate(cards):
        results = [nearest_cards(session, vector, embedder.name) for vector in vectors[2 * index:2 * index + 2]]
        candidates, margin = max(results, key=lambda result: result[0][0].similarity if result[0] else -1.0)
        recognitions.append(Recognition(corners=corners, candidates=candidates, margin=margin))
    return recognitions


def recognise_free(session: Session, embedder: Embedder, frame: np.ndarray) -> Recognition:
    """
    Recognises a card held up without a scan sheet: its edges are searched (or the guide frame's
    centre is taken when no edge stands out) on the frame scaled down to EDGE_SEARCH_WIDTH, the
    size the edge search is tuned for; corners refer to the full frame.
    """
    scale = min(1.0, EDGE_SEARCH_WIDTH / frame.shape[1])
    small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame
    detected = find_card(small)
    if detected is None:
        return recognise_image(session, embedder, guide_crop(small), None)
    corners = [(x / scale, y / scale) for x, y in detected.corners]
    return recognise_image(session, embedder, detected.image, corners)


def recognise(session: Session, embedder: Embedder, frame: np.ndarray) -> Recognition:
    """
    Recognises the card in a camera frame. On a scan sheet the markers locate the slots exactly
    and the sheet's patches balance the colours: the first slot holding a card is searched, and a
    sheet with empty slots only yields no candidates. Without a sheet, see `recognise_free`.
    """
    sheet = find_sheet(frame)
    if sheet is None:
        return recognise_free(session, embedder, frame)
    occupied = [slot for slot in sheet.slots if slot.occupied]
    if not occupied:
        return Recognition(corners=sheet.slots[0].corners, candidates=[], margin=0.0)
    return recognise_image(session, embedder, occupied[0].image, occupied[0].corners)
