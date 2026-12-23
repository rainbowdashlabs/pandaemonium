import time
from dataclasses import replace
from pathlib import Path

from sqlalchemy.orm import Session

from db.cards import Printing
from recognition.collector import set_codes
from recognition.detection import decode_image
from recognition.foil import FoilVerdict, collector_lines, collector_marker, decide_foil, foil_from_finishes, read_gloss
from recognition.sheet import find_sheet, slot_image
from services.captures import keep_gloss, label_finish
from services.collection import CollectionRejected, own_entry, refinish_copy
from services.sorting import SortedCard

FIELD_SLOT = 0


_SETS: tuple[float, set[str]] = (0.0, set())
SETS_SECONDS = 3600.0


def _known_sets(session: Session) -> set[str]:
    """Every set code the card data knows, read again at most every SETS_SECONDS, as card imports add sets."""
    global _SETS
    if time.monotonic() - _SETS[0] > SETS_SECONDS or not _SETS[1]:
        _SETS = (time.monotonic(), set_codes(session))
    return _SETS[1]


def printing_finishes(session: Session, card: SortedCard) -> list[str] | None:
    """The finishes the card's printing exists in, as far as the card data knows."""
    printing_id = card.printing_id or (card.card or {}).get("printing_id")
    printing = session.get(Printing, printing_id) if printing_id else None
    return list(printing.finishes) if printing is not None else None


def finish_known(session: Session, card: SortedCard) -> bool:
    """Whether the card data alone settles the card's finish, so the gloss light need not look."""
    return card.review or foil_from_finishes(printing_finishes(session, card)) is not None


def check_foil(session: Session, user_id: int, card: SortedCard, plain: bytes | None, glossed: bytes | None, reader,
               captures_root: Path | None) -> tuple[SortedCard, FoilVerdict]:
    """
    Settles whether a counted card is foil, from the printing's finishes, then the collector line
    (the lines the scan read where it read them, else read now on the plain frame with `reader`,
    when OCR is on), then the gloss spot. Both frames of the field are cut out with the plain
    frame's sheet mapping, since the machine and camera do not move between them, and without the
    colour balance, which would stretch a bright spot into white.

    A card booked in the wrong finish into the collection has that copy turned into the right one
    (`refinish_copy`); a card booked into a deck or counted for a check keeps its booking. The
    card's capture records the finish, the entry holding the copy now and the deciding signal, and
    with `captures_root` the glossed card image. Returns the card as it is booked now, with the
    verdict.
    """
    finishes = printing_finishes(session, card)
    marker, gloss, glossed_image = None, None, None
    if foil_from_finishes(finishes) is None:
        known_sets = _known_sets(session)
        marker = collector_marker(card.collector_lines, known_sets)
        plain_frame = decode_image(plain) if plain else None
        sheet = find_sheet(plain_frame) if plain_frame is not None else None
        if sheet is not None and len(sheet.slots) > FIELD_SLOT:
            if marker is None and reader is not None:
                marker = collector_marker(collector_lines(reader, plain_frame, sheet.slots[FIELD_SLOT].corners), known_sets)
            gloss_frame = decode_image(glossed) if glossed else None
            if gloss_frame is not None and gloss_frame.shape == plain_frame.shape:
                glossed_image = slot_image(gloss_frame, sheet, FIELD_SLOT, balanced=False)
                gloss = read_gloss(slot_image(plain_frame, sheet, FIELD_SLOT, balanced=False), glossed_image)
    verdict = decide_foil(finishes, marker, gloss)
    booked = card
    if verdict.foil is not None and verdict.foil != card.foil and card.entry_id is not None and card.deck_id is None \
            and not card.ticked:
        try:
            entry = refinish_copy(session, own_entry(session, user_id, card.entry_id), verdict.foil)
            booked = replace(card, entry_id=entry.id, foil=verdict.foil)
        except CollectionRejected:
            booked = card
    elif verdict.foil is not None:
        booked = replace(card, foil=verdict.foil)
    if card.capture_id:
        capture = label_finish(session, user_id, card.capture_id, booked.entry_id, verdict.foil, verdict.source)
        if capture is not None and captures_root is not None and glossed_image is not None:
            keep_gloss(captures_root, capture, glossed_image)
    return booked, verdict
