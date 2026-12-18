import re
from collections import defaultdict
from dataclasses import dataclass, field

from db.cards import Card
from services.formats import FORMATS

ANY_NUMBER = re.compile(r"A deck can have (any number of|up to (\w+)) cards named", re.IGNORECASE)
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


@dataclass(frozen=True)
class DeckLine:
    card: Card
    board: str
    quantity: int


@dataclass(frozen=True)
class Issue:
    """A broken deck rule; `code` is a key of the frontend's catalogue, `params` fill in its text."""

    code: str
    params: dict = field(default_factory=dict)


def is_basic_type_line(type_line: str) -> bool:
    """Whether a type line is that of a basic land, snow basics and Wastes included."""
    return "Basic" in type_line.split("—")[0] and "Land" in type_line


def is_basic_land(card: Card) -> bool:
    """Whether the card is a basic land, snow basics and Wastes included."""
    return is_basic_type_line(card.type_line)


def copy_limit(card: Card, format_limit: int) -> int | None:
    """How many copies of the card a deck may hold: any number of basic lands and of cards whose text allows it, else the format's limit."""
    if is_basic_land(card):
        return None
    match = ANY_NUMBER.search(card.oracle_text)
    if match:
        return None if match.group(1).lower() == "any number of" else NUMBER_WORDS.get(match.group(2).lower(), format_limit)
    return format_limit


def card_limit(card: Card, format_name: str) -> int | None:
    """How many copies of the card a deck of the format may hold: one if restricted there, else `copy_limit`; None for any number."""
    if card.legalities.get(format_name) == "restricted":
        return 1
    return copy_limit(card, FORMATS[format_name].max_copies)


def can_be_commander(card: Card) -> bool:
    """A legendary creature, or a card whose text allows it as commander."""
    front = card.type_line.split(" // ")[0]
    return ("Legendary" in front and "Creature" in front) or "can be your commander" in card.oracle_text


PARTNER_WITH = re.compile(r"^Partner with ([^\n(]+?)\s*(?:\(|$)", re.MULTILINE)
PARTNER = re.compile(r"^Partner(?:—([^\n(]+?))?\s*(?:\(|$)", re.MULTILINE)


def _front(card: Card) -> str:
    return card.name.split(" // ")[0]


def _partner_with(card: Card) -> str | None:
    match = PARTNER_WITH.search(card.oracle_text)
    return match.group(1).strip() if match else None


def _partner_group(card: Card) -> str | None:
    """`""` for plain Partner, the group name for restricted partners such as `Partner—Survivors`, None for neither."""
    match = PARTNER.search(card.oracle_text)
    return (match.group(1) or "").strip() if match else None


def chooses_background(card: Card) -> bool:
    return "choose a background" in card.oracle_text.lower()


def is_background(card: Card) -> bool:
    return "Background" in card.type_line


def is_commander_pair(first: Card, second: Card) -> bool:
    """
    Whether two cards may lead a deck together, read from their rules text rather than Scryfall's
    keyword list, which names a "Partner with" card a plain partner too: cards that partner with
    each other by name; two partners of the same group (plain Partner, or e.g. Partner—Survivors);
    two with Friends forever; a commander that chooses a Background with a Background; a Doctor's
    companion with a Time Lord Doctor.
    """
    first_with, second_with = _partner_with(first), _partner_with(second)
    if first_with or second_with:
        return first_with == _front(second) and second_with == _front(first)
    first_group, second_group = _partner_group(first), _partner_group(second)
    if first_group is not None and first_group == second_group:
        return True
    if "Friends forever" in first.oracle_text and "Friends forever" in second.oracle_text:
        return True
    for leader, other in ((first, second), (second, first)):
        if chooses_background(leader) and is_background(other):
            return True
        if "Doctor's companion" in leader.oracle_text and "Time Lord Doctor" in other.type_line:
            return True
    return False


def check_deck(format_name: str, lines: list[DeckLine]) -> list[Issue]:
    """
    The broken rules of a deck in its format: size, sideboard size, copies per card, legality of
    every card, and for commander decks the commanders and the colour identity. The maybe board
    counts for nothing; a commander deck may keep one companion in its sideboard, since the
    companion starts outside the game.
    """
    rules = FORMATS[format_name]
    issues: list[Issue] = []
    played = [line for line in lines if line.board != "maybe"]
    commanders = [line.card for line in played if line.board == "commander" for _ in range(line.quantity)]
    main_size = sum(line.quantity for line in played if line.board in ("main", "commander"))
    side_size = sum(line.quantity for line in played if line.board == "side")
    if rules.commander and any("Companion" in line.card.keywords for line in played if line.board == "side"):
        side_size -= 1
    if rules.exact_size and main_size != rules.deck_size:
        issues.append(Issue("deck.size.exact", {"expected": rules.deck_size, "actual": main_size}))
    elif not rules.exact_size and main_size < rules.deck_size:
        issues.append(Issue("deck.size.minimum", {"expected": rules.deck_size, "actual": main_size}))
    if side_size > rules.sideboard:
        issues.append(Issue("deck.sideboard", {"allowed": rules.sideboard, "actual": side_size}))
    copies: dict[str, int] = defaultdict(int)
    cards: dict[str, Card] = {}
    for line in played:
        copies[line.card.oracle_id] += line.quantity
        cards[line.card.oracle_id] = line.card
    for oracle_id, count in sorted(copies.items(), key=lambda item: cards[item[0]].name):
        card = cards[oracle_id]
        status = card.legalities.get(format_name, "not_legal")
        if status == "banned":
            issues.append(Issue("deck.banned", {"card": card.name}))
        elif status == "not_legal":
            issues.append(Issue("deck.notLegal", {"card": card.name}))
        limit = card_limit(card, format_name)
        if limit is not None and count > limit:
            issues.append(Issue("deck.copies", {"card": card.name, "allowed": limit, "actual": count}))
    if rules.commander:
        issues.extend(_commander_issues(commanders, played))
    elif commanders:
        issues.append(Issue("deck.commanderInFormat"))
    return issues


def other_formats(format_name: str, lines: list[DeckLine]) -> list[tuple[str, list[Issue]]]:
    """
    The deck checked against every other format of its kind (commander formats only against
    commander formats, the others among themselves, since their sizes differ anyway): each format
    with the rules the deck would break there, fewest first, then in the order of FORMATS.
    """
    commander = FORMATS[format_name].commander
    checked = [(name, check_deck(name, lines)) for name, rules in FORMATS.items()
               if name != format_name and rules.commander == commander]
    return sorted(checked, key=lambda item: len(item[1]))


def _commander_issues(commanders: list[Card], played: list[DeckLine]) -> list[Issue]:
    issues = []
    if not commanders:
        return [Issue("deck.commanderMissing")]
    pair = len(commanders) == 2 and is_commander_pair(*commanders)
    if len(commanders) > 2 or (len(commanders) == 2 and not pair):
        issues.append(Issue("deck.commanderCount", {"actual": len(commanders)}))
    for commander in commanders:
        background_of_pair = pair and is_background(commander)
        if not can_be_commander(commander) and not background_of_pair:
            issues.append(Issue("deck.commanderInvalid", {"card": commander.name}))
    identity = {color for commander in commanders for color in commander.color_identity}
    for line in played:
        outside = set(line.card.color_identity) - identity
        if line.board != "commander" and outside:
            issues.append(Issue("deck.identity", {"card": line.card.name, "colors": "".join(sorted(outside))}))
    return issues
