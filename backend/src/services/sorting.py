from dataclasses import dataclass

ROWS = 2
COLUMNS = 3
BINS = ROWS * COLUMNS
REVIEW_BIN = 0
REST_BIN = BINS - 1


@dataclass(frozen=True)
class SortedCard:
    """
    What the scan decided about the card in the sorter's field: counted for sure, or to review by
    hand; `problem` holds why a card that was recognised could not be booked (it goes to review).
    """

    review: bool
    card: dict | None
    problem: str | None = None


def bin_place(bin_index: int) -> tuple[int, int]:
    """
    Where a bin sits in the sorter: its row (0 at the back, 1 at the front) and column (0 to 2,
    from the sled's far right position to its home at the left), numbered row by row.
    """
    if not 0 <= bin_index < BINS:
        raise ValueError(f"no bin {bin_index}")
    return divmod(bin_index, COLUMNS)


def choose_bin(card: SortedCard) -> int:
    """The bin a card goes into: cards to review into REVIEW_BIN, every other card into REST_BIN."""
    return REVIEW_BIN if card.review else REST_BIN
