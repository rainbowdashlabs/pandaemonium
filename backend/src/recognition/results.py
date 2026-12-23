from dataclasses import dataclass, field

import numpy as np

from services.deck_rules import is_basic_type_line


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
    lang: str = "en"

    @property
    def basic_land(self) -> bool:
        """Whether the card is a basic land, whose printing is always kept to show its artwork."""
        return is_basic_type_line(self.type_line)


@dataclass(frozen=True)
class Recognition:
    """
    What a frame shows: the card's corners in the frame if its edges were found, and up to three
    candidates, best first. `margin` is how much more similar the best card is than the second; a
    small margin marks an uncertain result. `image` is the straightened card image that was
    searched (turned the way that matched); `read_name` the name OCR read on it, where it read one,
    `read_confidence` how sure the reader was (0 to 1) and `name_similarity` how closely the read
    name matched the card it decided for (0 to 1), where it decided. `read_collector` is what OCR
    read in the collector line (set code, number, language), where it read anything there, and
    `printing_read` whether the first candidate's printing was decided by it; `collector_lines` the
    raw lines read there, finish mark included.
    """

    corners: list[tuple[float, float]] | None
    candidates: list[Candidate]
    margin: float
    image: np.ndarray | None = field(default=None, compare=False, repr=False)
    read_name: str | None = None
    read_confidence: float | None = None
    name_similarity: float | None = None
    read_collector: str | None = None
    printing_read: bool = False
    collector_lines: tuple[str, ...] = ()
