import math
import re
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from db.cards import Card
from services.deck_rules import DeckLine
from services.formats import FORMATS

TARGETS_FILE = Path(__file__).resolve().parent.parent / "config" / "analysis.toml"
COLORS = "WUBRG"
SOURCE_COLORS = COLORS + "C"
PIP = re.compile(r"\{([^}]+)\}")
BASIC_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}
SEARCHES_LIBRARY = re.compile(r"search your library for ([^.]*)", re.IGNORECASE)
REQUIRED = {
    "lands": ("tolerance_ok", "tolerance_warn", "cheap_mana_value", "commander", "constructed"),
    "sources": ("warn_share", "commander_scale", "one_pip", "two_pips", "three_pips"),
    "roles": ("warn_share",),
    "synergy": ("ok_share", "warn_share"),
}


def load_targets(path: Path = TARGETS_FILE) -> dict:
    """
    The analysis targets from `config/analysis.toml`, checked for every key the analysis reads, so
    a broken copy stops the server at start rather than a request later:
    - `lands`: Frank Karsten's land count, base + per_mana_value × average mana value of the
      spells − per_cheap_card × ramp and draw spells of at most cheap_mana_value, for commander and
      for 60-card decks; fine within tolerance_ok of it, acceptable within tolerance_warn;
    - `sources`: coloured sources a colour needs after Karsten's 2022 table for 60-card decks, by
      the pips of the most demanding spell and the turn it is cast (its mana value, at least its
      pips): `one_pip` lists turns 1–6, `two_pips` 2–6, `three_pips` 3–6; commander decks multiply
      by commander_scale, a common approximation of his 99-card table rather than its exact values;
      below warn_share of the target counts as bad;
    - `roles`: cards per role tag, any tag of the catalogue, bad below warn_share of the target;
    - `synergy`: share of spells carrying one of the deck's mechanics, fine from ok_share.
    """
    with path.open("rb") as file:
        targets = tomllib.load(file)
    for section, keys in REQUIRED.items():
        for key in keys:
            if key not in targets.get(section, {}):
                raise ValueError(f"{path}: [{section}] lacks {key}")
    for group in ("commander", "constructed"):
        for key in ("base", "per_mana_value", "per_cheap_card"):
            if key not in targets["lands"][group]:
                raise ValueError(f"{path}: [lands.{group}] lacks {key}")
    return targets


@dataclass(frozen=True)
class Check:
    """
    One finding of the analysis: `status` is ok, warn, bad or info; `code` is a key of the
    frontend's catalogue, `params` fill in its text; `tags` names the roles or mechanics whose
    cards would help.
    """

    code: str
    status: str
    params: dict = field(default_factory=dict)
    tags: tuple[str, ...] = ()


@dataclass
class Analysis:
    """The numbers of a deck and the checks against the targets."""

    curve: dict[int, int]
    average_mana_value: float
    lands: int
    spells: int
    roles: dict[str, int]
    sources: dict[str, int]
    pips: dict[str, int]
    synergy: float | None
    checks: list[Check]


def is_land(card: Card) -> bool:
    """Whether the card's front face is a land."""
    return "Land" in card.type_line.split(" // ")[0]


def pips(card: Card) -> Counter:
    """
    The coloured mana symbols the card needs, per colour, taking for each colour the most any one
    face asks for, so both halves of a split card count. A hybrid symbol counts for each of its
    colours; a Phyrexian symbol counts for none, since life pays it; `{C}` counts as colourless.
    """
    needed = Counter()
    for face in card.mana_cost.split(" // "):
        counts = Counter()
        for symbol in PIP.findall(face):
            parts = symbol.split("/")
            if "P" in parts:
                continue
            for color in SOURCE_COLORS:
                if color in parts:
                    counts[color] += 1
        for color, count in counts.items():
            needed[color] = max(needed[color], count)
    return needed


def land_colors(card: Card, deck_colors: set[str]) -> set[str]:
    """
    The colours a land provides: what it taps for, and for a land that fetches others (Polluted
    Delta, Evolving Wilds) the basic types it may find, any deck colour for a basic land card.
    """
    colors = {mana for mana in card.produced_mana if mana in SOURCE_COLORS}
    for found in SEARCHES_LIBRARY.findall(card.oracle_text):
        named = {color for basic, color in BASIC_TYPES.items() if basic in found}
        if named:
            colors |= named
        elif "basic land" in found.lower():
            colors |= deck_colors
    return colors


def source_target(sources: dict, pips_needed: int, mana_value: float, commander: bool) -> int:
    """Karsten's sources for a spell with these pips cast on the turn of its mana value (at least its pips), see `load_targets`."""
    table = sources["one_pip"] if pips_needed == 1 else sources["two_pips"] if pips_needed == 2 else sources["three_pips"]
    first_turn = min(pips_needed, 3)
    turn = max(first_turn, min(int(mana_value) or 1, first_turn + len(table) - 1))
    value = table[turn - first_turn]
    return math.ceil(value * sources["commander_scale"]) if commander else value


def analyse(format_name: str, lines: list[DeckLine], tags: dict[str, set[str]], mechanics: list[str],
            targets: dict) -> Analysis:
    """
    Analyses the main deck and commanders of a deck: mana curve and average mana value of the
    spells, land count against Karsten's formula, coloured sources against his table, role counts
    and the share of spells that fit the deck's mechanics. `tags` holds each card's tags.
    """
    commander_format = FORMATS[format_name].commander
    group = "commander" if commander_format else "constructed"
    played = [line for line in lines if line.board in ("main", "commander")]
    spells = [line for line in played if not is_land(line.card)]
    lands = [line for line in played if is_land(line.card)]
    spell_count = sum(line.quantity for line in spells)
    land_count = sum(line.quantity for line in lands)
    curve: dict[int, int] = {value: 0 for value in range(8)}
    total_value = 0.0
    for line in spells:
        curve[min(7, int(line.card.mana_value))] += line.quantity
        total_value += line.card.mana_value * line.quantity
    average = total_value / spell_count if spell_count else 0.0
    role_targets = targets["roles"].get(group, {})
    roles = {role: sum(line.quantity for line in spells if role in tags.get(line.card.oracle_id, set()))
             for role in role_targets}
    cheap = cheap_spells([line.card for line in spells for _ in range(line.quantity)], tags, targets)
    demand = Counter()
    hardest: dict[str, tuple[int, float]] = {}
    for line in spells:
        for color, count in pips(line.card).items():
            demand[color] += count * line.quantity
            needed = source_target(targets["sources"], count, line.card.mana_value, commander_format)
            if color not in hardest or needed > hardest[color][1]:
                hardest[color] = (count, needed)
    deck_colors = {color for color in demand if color in COLORS} or set(COLORS)
    sources = {color: sum(line.quantity for line in lands if color in land_colors(line.card, deck_colors))
               for color in SOURCE_COLORS}
    fitting = None
    if mechanics and spell_count:
        fitting = sum(line.quantity for line in spells
                      if tags.get(line.card.oracle_id, set()) & set(mechanics)) / spell_count
    checks = [_land_check(land_count, average, cheap, targets, group, spell_count)]
    checks += _source_checks(sources, hardest, targets["sources"]["warn_share"])
    checks += _role_checks(roles, role_targets, targets["roles"]["warn_share"])
    checks.append(_synergy_check(fitting, targets["synergy"], mechanics))
    return Analysis(curve=curve, average_mana_value=round(average, 2), lands=land_count, spells=spell_count,
                    roles=roles, sources=sources, pips=dict(demand), synergy=fitting, checks=checks)


def land_target(targets: dict, group: str, average: float, cheap: int) -> float:
    """Frank Karsten's land count for spells of this average mana value with `cheap` ramp and draw spells, see `load_targets`."""
    formula = targets["lands"][group]
    return formula["base"] + formula["per_mana_value"] * average - formula["per_cheap_card"] * cheap


def cheap_spells(cards: list[Card], tags: dict[str, set[str]], targets: dict) -> int:
    """How many of the spells are ramp or draw of at most the cheap mana value, the term Karsten subtracts."""
    return sum(1 for card in cards if card.mana_value <= targets["lands"]["cheap_mana_value"]
               and tags.get(card.oracle_id, set()) & {"ramp", "draw"})


def _land_check(lands: int, average: float, cheap: int, targets: dict, group: str, spells: int) -> Check:
    if not spells:
        return Check("analysis.lands.noSpells", "info", {"lands": lands})
    target = land_target(targets, group, average, cheap)
    off = lands - target
    status = "ok" if abs(off) <= targets["lands"]["tolerance_ok"] else (
        "warn" if abs(off) <= targets["lands"]["tolerance_warn"] else "bad")
    code = "analysis.lands.ok" if status == "ok" else ("analysis.lands.few" if off < 0 else "analysis.lands.many")
    return Check(code, status, {"lands": lands, "target": round(target), "cheap": cheap})


def _source_checks(sources: dict[str, int], hardest: dict[str, tuple[int, int]], warn_share: float) -> list[Check]:
    checks = []
    for color in SOURCE_COLORS:
        if color not in hardest:
            continue
        pips_needed, target = hardest[color]
        have = sources[color]
        status = "ok" if have >= target else ("warn" if have >= math.ceil(target * warn_share) else "bad")
        checks.append(Check("analysis.sources", status, {"color": color, "sources": have, "target": target,
                                                         "pips": pips_needed}))
    return checks


def _role_checks(roles: dict[str, int], targets: dict[str, int], warn_share: float) -> list[Check]:
    checks = []
    for role, target in targets.items():
        have = roles.get(role, 0)
        status = "ok" if have >= target else ("warn" if have >= target * warn_share else "bad")
        checks.append(Check("analysis.role", status, {"role": role, "count": have, "target": target}, tags=(role,)))
    return checks


def _synergy_check(share: float | None, targets: dict, mechanics: list[str]) -> Check:
    if not mechanics:
        return Check("analysis.synergy.none", "info")
    if share is None:
        return Check("analysis.synergy.noSpells", "info")
    status = "ok" if share >= targets["ok_share"] else ("warn" if share >= targets["warn_share"] else "bad")
    return Check("analysis.synergy.share", status, {"share": round(share * 100)}, tags=tuple(mechanics))
