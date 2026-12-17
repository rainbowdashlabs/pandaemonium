
from dataclasses import replace

import cv2
import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from db.cards import Card, Printing, PrintingEmbedding
from recognition.art import land_printings
from recognition.detection import find_card, guide_crop, tighten
from recognition.embedding import Embedder
from recognition.ocr import NameCheck
from recognition.results import Candidate, Recognition
from recognition.sheet import find_sheet


NEIGHBOURS = 400
EDGE_SEARCH_WIDTH = 960
CARDS = 3


def nearest_cards(session: Session, vector: list[float], model: str, cards: int = CARDS) -> tuple[list[Candidate], float]:
    """
    Up to `cards` cards whose printings look most like the vector, one entry per card with its most
    similar printing, best first, and the margin of the best one. The search walks NEIGHBOURS
    printings, so a card with dozens of printings does not crowd out the others; if it still does,
    the margin is taken against the least similar printing seen, a lower bound of the true margin.
    """
    session.execute(text(f"SET LOCAL hnsw.ef_search = {NEIGHBOURS}"))
    distance = PrintingEmbedding.embedding.cosine_distance(vector)
    rows = session.execute(
        select(Printing.scryfall_id, Printing.oracle_id, Printing.set_code, Printing.collector_number,
               Printing.image_normal, Card.name, Card.type_line, Printing.printed_name, Printing.lang, distance)
        .select_from(PrintingEmbedding)
        .join(Printing, Printing.scryfall_id == PrintingEmbedding.scryfall_id)
        .join(Card, Card.oracle_id == Printing.oracle_id)
        .where(PrintingEmbedding.model == model)
        .order_by(distance).limit(NEIGHBOURS)).all()
    candidates: dict[str, Candidate] = {}
    for scryfall_id, oracle_id, set_code, number, image, name, type_line, printed_name, lang, cosine_distance in rows:
        if oracle_id not in candidates:
            candidates[oracle_id] = Candidate(oracle_id=oracle_id, name=name, similarity=1 - float(cosine_distance),
                                              printing_id=scryfall_id, set_code=set_code, collector_number=number,
                                              image_normal=image, type_line=type_line, printed_name=printed_name,
                                              lang=lang)
            if len(candidates) == cards:
                break
    found = list(candidates.values())
    if not found:
        return [], 0.0
    second = found[1].similarity if len(found) > 1 else 1 - float(rows[-1][-1])
    return found, found[0].similarity - second


def recognise_image(session: Session, embedder: Embedder, image: np.ndarray,
                    corners: list[tuple[float, float]] | None, names: NameCheck | None = None,
                    frame: np.ndarray | None = None) -> Recognition:
    """
    Looks up the most similar cards for a straightened card image and for it turned upside down,
    since a card may lie either way round; the way round whose best card is more similar wins.
    """
    return recognise_images(session, embedder, [(image, corners)], names, frame)[0]


def recognise_images(session: Session, embedder: Embedder,
                     cards: list[tuple[np.ndarray, list[tuple[float, float]] | None]],
                     names: NameCheck | None = None, frame: np.ndarray | None = None) -> list[Recognition]:
    """
    `recognise_image` for several straightened card images, embedded in one batch, each cut again at
    the card's own edge first where sleeve or table was cut out with it (`tighten`). With `names`,
    each result is checked against the card's name line as read by OCR (see `NameCheck.refine`),
    and with the camera `frame` the cards' corners refer to, against its collector line too. A
    basic land's printing is chosen by its artwork (see `land_printings`) unless the collector line
    decided it.
    """
    if not cards:
        return []
    tightened = [tighten(image) for image, _ in cards]
    images = [turned for image in tightened for turned in (image, cv2.rotate(image, cv2.ROTATE_180))]
    vectors = embedder.embed(images)
    recognitions = []
    winners: list[np.ndarray] = []
    for index, (_, corners) in enumerate(cards):
        results = [nearest_cards(session, vector, embedder.name) for vector in vectors[2 * index:2 * index + 2]]
        turned = max(range(2), key=lambda way: results[way][0][0].similarity if results[way][0] else -1.0)
        candidates, margin = results[turned]
        recognition = Recognition(corners=corners, candidates=candidates, margin=margin, image=images[2 * index + turned])
        if names is not None:
            recognition = names.refine(session, recognition, images[2 * index + turned], frame, bool(turned))
        recognitions.append(recognition)
        winners.append(images[2 * index + turned])
    found = [index for index, recognition in enumerate(recognitions) if recognition.candidates and not recognition.printing_read]
    best = land_printings(session, embedder, [(recognitions[index].candidates[0], winners[index]) for index in found])
    for index, candidate in zip(found, best):
        recognitions[index] = replace(recognitions[index], candidates=[candidate, *recognitions[index].candidates[1:]])
    return recognitions


def recognise_free(session: Session, embedder: Embedder, frame: np.ndarray, names: NameCheck | None = None) -> Recognition:
    """
    Recognises a card held up without a scan sheet: its edges are searched (or the guide frame's
    centre is taken when no edge stands out) on the frame scaled down to EDGE_SEARCH_WIDTH, the
    size the edge search is tuned for; corners refer to the full frame.
    """
    scale = min(1.0, EDGE_SEARCH_WIDTH / frame.shape[1])
    small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame
    detected = find_card(small)
    if detected is None:
        return recognise_image(session, embedder, guide_crop(small), None, names)
    corners = [(x / scale, y / scale) for x, y in detected.corners]
    return recognise_image(session, embedder, detected.image, corners, names, frame)


def recognise(session: Session, embedder: Embedder, frame: np.ndarray, names: NameCheck | None = None) -> Recognition:
    """
    Recognises the card in a camera frame. On a scan sheet the markers locate the slots exactly
    and the sheet's patches balance the colours: the first slot holding a card is searched, and a
    sheet with empty slots only yields no candidates. Without a sheet, see `recognise_free`.
    """
    sheet = find_sheet(frame)
    if sheet is None:
        return recognise_free(session, embedder, frame, names)
    occupied = [slot for slot in sheet.slots if slot.occupied]
    if not occupied:
        return Recognition(corners=sheet.slots[0].corners, candidates=[], margin=0.0)
    return recognise_image(session, embedder, occupied[0].image, occupied[0].corners, names, frame)
