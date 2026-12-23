from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

ROWS = 2
COLUMNS = 3
BINS = ROWS * COLUMNS
REVIEW_BIN = 0
REST_BIN = BINS - 1
RULE_BINS = tuple(range(REVIEW_BIN + 1, REST_BIN))
COLOURS = ("W", "U", "B", "R", "G")
MAX_RULES = 10
MAX_CONDITIONS = 8


@dataclass(frozen=True)
class SortedCard:
    """
    What the scan decided about the card in the sorter's field: counted for sure, or to review by
    hand; `problem` holds why a card that was recognised could not be booked (it goes to review).
    For a counted card, `entry_id` is the collection entry it was booked into (none for a deck check
    or a deck), `deck_id` the deck it went into, and `ticked_check_id` the deck check it counted for.
    `booked` is false for a card picked from the review list and not booked yet; the rules count it
    as if it were, as they count every other sorted card.
    """

    review: bool
    card: dict | None
    problem: str | None = None
    entry_id: int | None = None
    deck_id: int | None = None
    printing_id: str | None = None
    foil: bool = False
    ticked_check_id: int | None = None
    booked: bool = True
    capture_id: str | None = None
    collector_lines: tuple[str, ...] = ()

    @property
    def ticked(self) -> bool:
        return self.ticked_check_id is not None


def _ordered(condition):
    """Refuses bounds whose minimum lies above their maximum, which no card could meet."""
    if condition.min is not None and condition.max is not None and condition.min > condition.max:
        raise ValueError("plan.bounds")
    return condition


class DeckCheckCondition(BaseModel):
    """The running deck check still needs a copy of the card; a card sorted by it counts for the check."""

    kind: Literal["deck_check"]
    check_id: int


class DeckCondition(BaseModel):
    """The card is on the list of the deck (any board)."""

    kind: Literal["deck"]
    deck_id: int


class LocationCondition(BaseModel):
    """Copies of the card already lie at the location, not counting the one just scanned."""

    kind: Literal["location"]
    location_id: int


class DuplicatesCondition(BaseModel):
    """The user owns more than `more_than` copies of the card, the one just scanned included."""

    kind: Literal["duplicates"]
    more_than: int = Field(ge=0, le=999)


class ColoursCondition(BaseModel):
    """
    The card's colours (or colour identity): exactly the chosen ones, all of them among others,
    none at all, or more than one.
    """

    kind: Literal["colours"]
    mode: Literal["exact", "includes", "colourless", "multicoloured"]
    colours: list[Literal["W", "U", "B", "R", "G"]] = Field(default_factory=list, max_length=5)
    identity: bool = False

    @model_validator(mode="after")
    def colours_for_mode(self) -> "ColoursCondition":
        if self.mode in ("exact", "includes") and not self.colours:
            raise ValueError("plan.coloursEmpty")
        return self


class TypeCondition(BaseModel):
    """The card's type line contains the word, such as Land, Creature or Legendary."""

    kind: Literal["type"]
    word: str = Field(min_length=1, max_length=40)


class RarityCondition(BaseModel):
    """The printing has one of the rarities."""

    kind: Literal["rarity"]
    rarities: list[Literal["common", "uncommon", "rare", "mythic", "special", "bonus"]] = Field(min_length=1)


class SetCondition(BaseModel):
    """The printing is from one of the sets (Scryfall's set codes)."""

    kind: Literal["set"]
    sets: list[Annotated[str, Field(min_length=2, max_length=16)]] = Field(min_length=1, max_length=50)


class ManaValueCondition(BaseModel):
    """The card's mana value lies within the bounds; an open bound is none."""

    kind: Literal["mana_value"]
    min: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    max: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)

    @model_validator(mode="after")
    def ordered(self) -> "ManaValueCondition":
        return _ordered(self)


class PriceCondition(BaseModel):
    """The printing's price in EUR (its foil price for a foil) lies within the bounds; a card without a price never does."""

    kind: Literal["price"]
    min: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)
    max: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)

    @model_validator(mode="after")
    def ordered(self) -> "PriceCondition":
        return _ordered(self)


class FoilCondition(BaseModel):
    """The card was booked as foil."""

    kind: Literal["foil"]


Condition = Annotated[DeckCheckCondition | DeckCondition | LocationCondition | DuplicatesCondition | ColoursCondition
                      | TypeCondition | RarityCondition | SetCondition | ManaValueCondition | PriceCondition
                      | FoilCondition, Field(discriminator="kind")]


class Rule(BaseModel):
    """A rule of a bin: it matches a card when all its conditions do."""

    conditions: list[Condition] = Field(min_length=1, max_length=MAX_CONDITIONS)


class PlanBin(BaseModel):
    """A bin of a plan: its label, the location its cards are booked to, and its rules (any one matching is enough)."""

    label: str = Field(default="", max_length=80)
    location_id: int | None = None
    rules: list[Rule] = Field(default_factory=list, max_length=MAX_RULES)


@dataclass(frozen=True)
class CardFacts:
    """What the rules look at of one sorted card, gathered from the database."""

    colours: frozenset[str]
    identity: frozenset[str]
    type_line: str
    mana_value: float
    rarity: str | None
    set_code: str | None
    price: Decimal | None
    foil: bool
    owned: int
    at_locations: dict[int, int] = field(default_factory=dict)
    in_decks: frozenset[int] = frozenset()
    needed_by_checks: frozenset[int] = frozenset()


def bin_place(bin_index: int) -> tuple[int, int]:
    """
    Where a bin sits in the sorter: its row (0 at the back, 1 at the front) and column (0 to 2,
    from the sled's far right position to its home at the left), numbered row by row.
    """
    if not 0 <= bin_index < BINS:
        raise ValueError(f"no bin {bin_index}")
    return divmod(bin_index, COLUMNS)


def _within(value: float | Decimal | None, low: float | None, high: float | None) -> bool:
    if value is None:
        return False
    return (low is None or value >= Decimal(str(low))) and (high is None or value <= Decimal(str(high)))


def _colours_match(condition: ColoursCondition, facts: CardFacts) -> bool:
    colours = facts.identity if condition.identity else facts.colours
    if condition.mode == "colourless":
        return not colours
    if condition.mode == "multicoloured":
        return len(colours) > 1
    wanted = frozenset(condition.colours)
    return colours == wanted if condition.mode == "exact" else wanted <= colours


def condition_matches(condition: Condition, facts: CardFacts) -> bool:
    """Whether one condition holds for the card."""
    match condition:
        case DeckCheckCondition(check_id=check_id):
            return check_id in facts.needed_by_checks
        case DeckCondition(deck_id=deck_id):
            return deck_id in facts.in_decks
        case LocationCondition(location_id=location_id):
            return facts.at_locations.get(location_id, 0) > 0
        case DuplicatesCondition(more_than=more_than):
            return facts.owned > more_than
        case ColoursCondition():
            return _colours_match(condition, facts)
        case TypeCondition(word=word):
            return word.casefold() in facts.type_line.casefold()
        case RarityCondition(rarities=rarities):
            return facts.rarity in rarities
        case SetCondition(sets=sets):
            return facts.set_code is not None and facts.set_code.casefold() in {code.casefold() for code in sets}
        case ManaValueCondition(min=low, max=high):
            return _within(Decimal(str(facts.mana_value)), low, high)
        case PriceCondition(min=low, max=high):
            return _within(facts.price, low, high)
        case FoilCondition():
            return facts.foil
    return False


def rule_matches(rule: Rule, facts: CardFacts) -> bool:
    return all(condition_matches(condition, facts) for condition in rule.conditions)


def choose_bin(card: SortedCard, bins: dict[int, PlanBin] | None = None, facts: CardFacts | None = None) -> int:
    """
    The bin a card goes into: a card to review into REVIEW_BIN; a counted one into the first of the
    rule bins (RULE_BINS, in order) with a matching rule, else into REST_BIN.
    """
    if card.review:
        return REVIEW_BIN
    if bins is None or facts is None:
        return REST_BIN
    for bin_index in RULE_BINS:
        plan_bin = bins.get(bin_index)
        if plan_bin is not None and any(rule_matches(rule, facts) for rule in plan_bin.rules):
            return bin_index
    return REST_BIN


def needed_checks(rules: list[Rule]) -> set[int]:
    """The deck checks the rules ask about."""
    return {condition.check_id for rule in rules for condition in rule.conditions if isinstance(condition, DeckCheckCondition)}
