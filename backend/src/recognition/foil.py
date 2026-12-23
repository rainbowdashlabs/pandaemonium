import math
from dataclasses import dataclass

import cv2
import numpy as np

from recognition.collector import LANGUAGES, SET_CODE_LENGTHS, collector_area, detail_image

LIT_DIFFERENCE = 35
MIN_LIT_SHARE = 0.002
CLIPPED_VALUE = 250
COLOURED_SATURATION = 40
MIN_COLOURED_SHARE = 0.2
PLAIN_COLOURED_SHARE = 0.1
MAX_PLAIN_CLIPPED_SHARE = 0.5
FOIL_HUE_SPREAD = 0.35
FOIL_MARKS = "★☆*"
PLAIN_MARKS = "•·"


@dataclass(frozen=True)
class GlossReading:
    """
    How the card's gloss spot looks. `lit_share` is the share of the card the gloss light made
    clearly brighter. Of those lit pixels, `clipped_share` turned (nearly) white and `coloured_share`
    kept a clear colour; `hue_spread` is how widely the coloured ones' hues spread (0 all one hue, 1
    evenly around the circle). Clipped pixels have no hue worth reading and are left out of it.
    """

    lit_share: float
    clipped_share: float
    coloured_share: float
    hue_spread: float

    @property
    def foil(self) -> bool | None:
        """
        True for a spot with many coloured pixels of widely spread hues, as a foil's rainbow throws
        back; False for a spot of hardly any colour that did not clip, as plain card and sleeve show;
        None when unlit, mostly clipped (a foil's white core, say) or in between.
        """
        if self.lit_share < MIN_LIT_SHARE:
            return None
        if self.coloured_share >= MIN_COLOURED_SHARE and self.hue_spread >= FOIL_HUE_SPREAD:
            return True
        if self.coloured_share <= PLAIN_COLOURED_SHARE and self.clipped_share <= MAX_PLAIN_CLIPPED_SHARE:
            return False
        return None


@dataclass(frozen=True)
class FoilVerdict:
    """Whether the card is foil, and which signal said so (`finishes`, `collector`, `gloss`); None when no signal was sure."""

    foil: bool | None
    source: str | None


def read_gloss(plain: np.ndarray, glossed: np.ndarray) -> GlossReading:
    """
    Compares the card under the even hood light (`plain`) with the same card with the gloss light
    on as well (`glossed`), both straightened and balanced alike: the pixels the gloss light made
    clearly brighter are its reflection, and the hues of those that kept a colour tell a foil's
    rainbow from a plain sheen.
    """
    plain_hsv = cv2.cvtColor(plain, cv2.COLOR_BGR2HSV).astype(np.float32)
    gloss_hsv = cv2.cvtColor(glossed, cv2.COLOR_BGR2HSV).astype(np.float32)
    lit = (gloss_hsv[..., 2] - plain_hsv[..., 2]) > LIT_DIFFERENCE
    count = int(lit.sum())
    if count == 0:
        return GlossReading(0.0, 0.0, 0.0, 0.0)
    clipped = lit & (gloss_hsv[..., 2] >= CLIPPED_VALUE)
    coloured = lit & ~clipped & (gloss_hsv[..., 1] >= COLOURED_SATURATION)
    spread = 0.0
    if coloured.any():
        angles = gloss_hsv[..., 0][coloured] * (2 * math.pi / 180.0)
        spread = 1.0 - math.hypot(float(np.cos(angles).mean()), float(np.sin(angles).mean()))
    return GlossReading(count / lit.size, int(clipped.sum()) / count, int(coloured.sum()) / count, spread)


def collector_marker(lines: list[str] | tuple[str, ...], known_sets: set[str]) -> bool | None:
    """
    The finish mark the collector line prints between set code and language: a star on foils, a dot
    on others (`XLN ★ EN` against `XLN • EN`). Only a line that begins with a known set code, then
    the mark, then a known language counts, so text elsewhere on the card is never taken for one.
    None when no line shows either mark.
    """
    for line in lines:
        text = line.strip().casefold()
        for length in SET_CODE_LENGTHS:
            code = text[:length]
            if code not in known_sets:
                continue
            rest = text[length:].lstrip()
            if not rest or rest[0] not in FOIL_MARKS + PLAIN_MARKS:
                continue
            after = rest[1:].lstrip()
            if any(after.startswith(lang) and not after[len(lang):len(lang) + 1].isalpha() for lang in LANGUAGES):
                return rest[0] in FOIL_MARKS
    return None


def collector_lines(reader, frame: np.ndarray, corners) -> list[str]:
    """The lines read in the collector block of the card at `corners` in the frame, either way round."""
    lines: list[str] = []
    for turned in (False, True):
        detail = detail_image(frame, corners, turned)
        if detail is None:
            break
        lines += reader.read_lines(collector_area(detail))
    return lines


def foil_from_finishes(finishes: list[str] | None) -> bool | None:
    """The finish when the printing exists in only one: foil only, or never foil; None when it exists in both or is unknown."""
    kinds = set(finishes or ())
    if not kinds:
        return None
    if kinds <= {"foil", "etched"}:
        return True
    if "foil" not in kinds and "etched" not in kinds:
        return False
    return None


def decide_foil(finishes: list[str] | None, marker: bool | None, gloss: GlossReading | None) -> FoilVerdict:
    """Whether the card is foil, from the surest signal there is: the printing's finishes, the collector line, the gloss spot."""
    known = foil_from_finishes(finishes)
    if known is not None:
        return FoilVerdict(known, "finishes")
    if marker is not None:
        return FoilVerdict(marker, "collector")
    if gloss is not None and gloss.foil is not None:
        return FoilVerdict(gloss.foil, "gloss")
    return FoilVerdict(None, None)
