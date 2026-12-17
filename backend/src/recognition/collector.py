import re

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.cards import Printing
from recognition.detection import CARD_HEIGHT, CARD_WIDTH

DETAIL_SCALE = 3
DETAIL_MIN_HEIGHT = 300
COLLECTOR_TOP = 0.86
COLLECTOR_RIGHT = 0.6
SET_CODE_LENGTHS = (5, 4, 3)
LANGUAGES = ("en", "de", "fr", "it", "es", "pt", "ja", "ko", "ru", "zhs", "zht", "ph")
NUMBER = re.compile(r"(?<![0-9])0*([0-9]{1,4})(?:\s*/\s*[0-9]{1,4})?(?![0-9])")


def detail_image(frame: np.ndarray, corners: list[tuple[float, float]], turned: bool) -> np.ndarray | None:
    """
    The card cut out of the camera frame at DETAIL_SCALE times the size of a straightened card
    image, turned the way the card image was searched, so small print such as the collector line
    keeps every pixel the frame has. None when the card is smaller than DETAIL_MIN_HEIGHT pixels in
    the frame, where that print cannot be read anyway.
    """
    points = np.float32(corners)
    height = max(np.linalg.norm(points[3] - points[0]), np.linalg.norm(points[2] - points[1]))
    if height < DETAIL_MIN_HEIGHT:
        return None
    width, tall = CARD_WIDTH * DETAIL_SCALE, CARD_HEIGHT * DETAIL_SCALE
    target = np.float32([[0, 0], [width, 0], [width, tall], [0, tall]])
    card = cv2.warpPerspective(frame, cv2.getPerspectiveTransform(points, target), (width, tall))
    return cv2.rotate(card, cv2.ROTATE_180) if turned else card


def collector_area(card: np.ndarray) -> np.ndarray:
    """The bottom left of a card, where modern cards print collector number, rarity, set code and language."""
    height, width = card.shape[:2]
    return card[int(height * COLLECTOR_TOP):, :int(width * COLLECTOR_RIGHT)]


def set_codes(session: Session) -> set[str]:
    """Every set code the card data knows."""
    return set(session.scalars(select(Printing.set_code).distinct()))


def parse_collector(lines: list[str], known_sets: set[str]) -> tuple[str, str, str | None] | None:
    """
    Set code, collector number and language from the read lines of a collector block, such as
    `138/279 U` and `XLN • DE` or `C 0159` and `LCI • EN`: the set code is the longest known code
    a line begins with (punctuation and spaces ignored), the language the two or three letters right
    after it if they name one, the number the first number on the nearest other line (the one above
    first, where modern cards print it), without leading zeros.
    None when no line begins with a known set code or no number is read.
    """
    for index, line in enumerate(lines):
        squeezed = re.sub(r"[^0-9a-z]", "", line.casefold())
        code = next((squeezed[:length] for length in SET_CODE_LENGTHS if squeezed[:length] in known_sets), None)
        if code is None:
            continue
        rest = squeezed[len(code):]
        lang = next((lang for lang in sorted(LANGUAGES, key=len, reverse=True) if rest.startswith(lang)), None)
        nearest = sorted((other for other in range(len(lines)) if other != index),
                         key=lambda other: (abs(other - index), other > index))
        for other in (lines[position] for position in nearest):
            number = NUMBER.search(other)
            if number:
                return code, number.group(1), lang
    return None


def collector_text(found: tuple[str, str, str | None]) -> str:
    """Set code, number and language as the card prints them, such as `VOW · 252 · EN`."""
    code, number, lang = found
    return " · ".join(part for part in (code.upper(), number, lang.upper() if lang else None) if part)


def find_printing(session: Session, found: tuple[str, str, str | None]) -> Printing | None:
    """The printing of that set and collector number, in the language read where there is one in it."""
    code, number, lang = found
    printings = session.scalars(select(Printing).where(Printing.set_code == code, Printing.collector_number == number)).all()
    return next((printing for printing in printings if printing.lang == lang), printings[0] if printings else None)
