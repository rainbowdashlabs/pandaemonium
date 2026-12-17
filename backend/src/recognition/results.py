from dataclasses import dataclass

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
    small margin marks an uncertain result.
    """

    corners: list[tuple[float, float]] | None
    candidates: list[Candidate]
    margin: float
