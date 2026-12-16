from dataclasses import dataclass


@dataclass(frozen=True)
class Format:
    """The deck rules of a format: deck size, copies per card, sideboard and whether it has commanders."""

    name: str
    commander: bool
    deck_size: int
    exact_size: bool
    max_copies: int
    sideboard: int


FORMATS = {
    "commander": Format("commander", commander=True, deck_size=100, exact_size=True, max_copies=1, sideboard=0),
    "standard": Format("standard", commander=False, deck_size=60, exact_size=False, max_copies=4, sideboard=15),
    "pioneer": Format("pioneer", commander=False, deck_size=60, exact_size=False, max_copies=4, sideboard=15),
    "modern": Format("modern", commander=False, deck_size=60, exact_size=False, max_copies=4, sideboard=15),
    "legacy": Format("legacy", commander=False, deck_size=60, exact_size=False, max_copies=4, sideboard=15),
    "vintage": Format("vintage", commander=False, deck_size=60, exact_size=False, max_copies=4, sideboard=15),
    "pauper": Format("pauper", commander=False, deck_size=60, exact_size=False, max_copies=4, sideboard=15),
}

BOARDS = ("commander", "main", "side", "maybe")
