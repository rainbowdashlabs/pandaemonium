import math
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import literal, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session
from sqlalchemy.types import String

from db.cards import Card, CardTag, CardTextEmbedding
from db.decks import Deck
from services.analysis import cheap_spells, is_land, land_colors, land_target, pips
from services.deck_rules import card_limit, is_basic_land
from services.formats import FORMATS
from services.suggestions import COLORS, deck_colors, free_cards
from services.tag_catalogue import BY_NAME, TagKind

BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
WASTES = "Wastes"
NEUTRAL_MANA_VALUE = 3.0
EXPENSIVE = 6
EXPENSIVE_SHARE = 0.1
DERIVED_MECHANICS = 2
UNOWNED_POOL = 400
BUY_LIST = 15
WEIGHTS = {"mechanic": 2.0, "similarity": 1.5, "popularity": 0.5, "keyword": 0.5}


class BuildRejected(ValueError):
    """The deck lacks what the builder needs; the message is a key of the frontend's catalogue."""


@dataclass
class Candidate:
    """A card the builder may add, with its tags, how many copies are free and how many it may add at most."""

    card: Card
    tags: set[str]
    room: int
    score: float = 0.0
    similarity: float = 0.0


@dataclass
class Pick:
    """A card the builder proposes, how many copies, and why: a role, the deck's mechanics, similar play, or mana."""

    card: Card
    quantity: int
    reason: str
    score: float


@dataclass
class Proposal:
    picks: list[Pick] = field(default_factory=list)
    buy: list[Pick] = field(default_factory=list)
    lands_target: int = 0
    mechanics: list[str] = field(default_factory=list)


def popularity(card: Card) -> float:
    """How often decks play the card, from 1 for EDHREC rank 1 down to 0 at rank 30 000 or no rank."""
    if not card.edhrec_rank:
        return 0.0
    return max(0.0, 1 - math.log10(card.edhrec_rank) / math.log10(30_000))


def _tags_of(session: Session, oracle_ids: set[str]) -> dict[str, set[str]]:
    tags: dict[str, set[str]] = {}
    if oracle_ids:
        for oracle_id, tag in session.execute(select(CardTag.oracle_id, CardTag.tag).where(CardTag.oracle_id.in_(oracle_ids))):
            tags.setdefault(oracle_id, set()).add(tag)
    return tags


def _seeds(rows) -> list[Card]:
    """The cards the deck starts from: its commanders, else the cards of its main deck."""
    commanders = [card for line, card in rows if line.board == "commander"]
    return commanders or [card for line, card in rows if line.board == "main"]


def _mechanics(deck: Deck, seeds: list[Card], tags: dict[str, set[str]]) -> list[str]:
    """The deck's mechanics, else the DERIVED_MECHANICS mechanic tags most common among its start cards."""
    if deck.mechanics:
        return list(deck.mechanics)
    counts = Counter(tag for card in seeds for tag in tags.get(card.oracle_id, set())
                     if tag in BY_NAME and BY_NAME[tag].kind == TagKind.MECHANIC)
    return [tag for tag, _ in counts.most_common(DERIVED_MECHANICS)]


def _colors(deck: Deck, rows, requested: list[str] | None) -> list[str]:
    commanders = [card for line, card in rows if line.board == "commander"]
    if FORMATS[deck.format].commander and not commanders:
        raise BuildRejected("builder.commanderMissing")
    if commanders:
        return deck_colors(deck, [], commanders)
    if requested:
        return [color for color in COLORS if color in requested]
    colors = deck_colors(deck, [card for _, card in rows], [])
    if not colors:
        raise BuildRejected("builder.colors")
    return colors


def _seed_vector(session: Session, seeds: list[Card], model: str) -> np.ndarray | None:
    """The mean text embedding of the start cards."""
    if not seeds:
        return None
    vectors = session.scalars(select(CardTextEmbedding.embedding).where(
        CardTextEmbedding.oracle_id.in_([card.oracle_id for card in seeds]), CardTextEmbedding.model == model)).all()
    if not vectors:
        return None
    mean = np.mean(np.asarray(vectors, dtype=np.float32), axis=0)
    return mean / (np.linalg.norm(mean) or 1)


def _candidates(session: Session, deck: Deck, in_deck: dict[str, int], colors: list[str], exclude: set[str],
                owned: bool, seed: np.ndarray | None, model: str) -> list[Candidate]:
    """
    Legal cards in the colours that are not excluded: with `owned` those with free copies, else the
    UNOWNED_POOL most similar ones without. Cards already in the deck count only in decks without a
    commander, for the copies they may still add.
    """
    free = free_cards(deck.user_id)
    commander = FORMATS[deck.format].commander
    blocked = exclude | (set(in_deck) if commander or not owned else set())
    conditions = (Card.color_identity.contained_by(literal(colors, ARRAY(String(1)))),
                  Card.legalities[deck.format].astext.in_(("legal", "restricted")),
                  Card.oracle_id.not_in(blocked) if blocked else True)
    if owned:
        statement = select(Card, free.c.free).join(free, free.c.oracle_id == Card.oracle_id).where(*conditions)
    else:
        if seed is None:
            return []
        statement = (select(Card, literal(0)).join(CardTextEmbedding, CardTextEmbedding.oracle_id == Card.oracle_id)
                     .where(*conditions, Card.oracle_id.not_in(select(free.c.oracle_id)),
                            CardTextEmbedding.model == model)
                     .order_by(CardTextEmbedding.embedding.cosine_distance(seed.tolist())).limit(UNOWNED_POOL))
    rows = session.execute(statement).all()
    ids = {card.oracle_id for card, _ in rows}
    tags = _tags_of(session, ids)
    vectors = dict(session.execute(select(CardTextEmbedding.oracle_id, CardTextEmbedding.embedding).where(
        CardTextEmbedding.oracle_id.in_(ids), CardTextEmbedding.model == model)).all()) if ids else {}
    candidates = []
    for card, copies in rows:
        limit = card_limit(card, deck.format)
        limit = (limit if limit is not None else FORMATS[deck.format].max_copies) - in_deck.get(card.oracle_id, 0)
        room = min(int(copies), limit) if owned else 1
        if room <= 0:
            continue
        candidate = Candidate(card=card, tags=tags.get(card.oracle_id, set()), room=room)
        if seed is not None and card.oracle_id in vectors:
            candidate.similarity = float(np.dot(np.asarray(vectors[card.oracle_id], dtype=np.float32), seed))
        candidates.append(candidate)
    return candidates


def _score(candidate: Candidate, mechanics: set[str], keywords: set[str]) -> float:
    shared_keywords = {keyword.lower() for keyword in candidate.card.keywords} & keywords
    return (WEIGHTS["mechanic"] * len(candidate.tags & mechanics)
            + WEIGHTS["similarity"] * candidate.similarity
            + WEIGHTS["popularity"] * popularity(candidate.card)
            + WEIGHTS["keyword"] * min(2, len(shared_keywords)))


class _Plan:
    """The proposal while it grows: the picks, the spells of deck and picks, and the room left."""

    def __init__(self, deck_size: int, have: int, spells: list[Card], expensive_room: int):
        self.picks: list[Pick] = []
        self.taken: dict[str, Pick] = {}
        self.spells = list(spells)
        self.room = deck_size - have
        self.expensive_room = expensive_room

    def allowed(self, candidate: Candidate, wanted: int) -> int:
        """How many copies of the candidate fit: its room, the deck's room and, for expensive spells, the expensive cap."""
        quantity = min(candidate.room, wanted, self.room)
        if candidate.card.mana_value >= EXPENSIVE and not is_land(candidate.card):
            quantity = min(quantity, self.expensive_room)
        return max(0, quantity)

    def take(self, candidate: Candidate, reason: str, wanted: int) -> int:
        """Adds copies of the candidate; a card taken before gains copies on its first pick, which keeps its reason."""
        quantity = self.allowed(candidate, wanted)
        if quantity == 0:
            return 0
        if candidate.card.oracle_id in self.taken:
            self.taken[candidate.card.oracle_id].quantity += quantity
        else:
            pick = Pick(candidate.card, quantity, reason, round(candidate.score, 3))
            self.picks.append(pick)
            self.taken[candidate.card.oracle_id] = pick
        candidate.room -= quantity
        self.room -= quantity
        if not is_land(candidate.card):
            self.spells.extend([candidate.card] * quantity)
            if candidate.card.mana_value >= EXPENSIVE:
                self.expensive_room -= quantity
        return quantity


def build(session: Session, deck: Deck, rows, targets: dict, text_model: str, exclude: set[str] = frozenset(),
          colors: list[str] | None = None, buy_list: bool = False) -> Proposal:
    """
    Proposes cards from the user's collection that fill the deck up to its format's size, without
    changing it. The start cards are the commanders, else the main deck; the mechanics are the
    deck's own, else derived from the start cards' tags. Every candidate scores by fit to the
    mechanics, shared keywords with the start cards, text similarity to them and popularity.
    Spells come first, for a land count estimated at a neutral average mana value: the roles of the
    targets up to their counts, then the best cards, at most EXPENSIVE_SHARE of the spells at mana
    value EXPENSIVE or more. Then lands up to Frank Karsten's count for the real curve, own
    non-basic lands in the colours first, the rest basic lands by the colours' mana symbols minus
    what the non-basic lands give; when the land count leaves room, more spells fill it, and basic
    lands once no spell is left. Decks without a commander take copies up to the card's limit and
    the free copies, also of cards already in the deck. `exclude` keeps cards out; with `buy_list`
    the BUY_LIST best cards without free copies are named too.
    """
    rules = FORMATS[deck.format]
    group = "commander" if rules.commander else "constructed"
    chosen_colors = _colors(deck, rows, colors)
    seeds = _seeds(rows)
    in_deck: dict[str, int] = Counter()
    for line, card in rows:
        if line.board in ("main", "commander", "side"):
            in_deck[card.oracle_id] += line.quantity
    played = [(line, card) for line, card in rows if line.board in ("main", "commander")]
    tags = _tags_of(session, {card.oracle_id for _, card in rows})
    mechanics = _mechanics(deck, seeds, tags)
    keywords = {keyword.lower() for card in seeds for keyword in card.keywords}
    seed = _seed_vector(session, seeds, text_model)
    existing_spells = [card for line, card in played if not is_land(card) for _ in range(line.quantity)]
    existing_lands = [card for line, card in played if is_land(card) for _ in range(line.quantity)]
    have = sum(line.quantity for line, _ in played)
    proposal = Proposal(mechanics=mechanics)
    if have < rules.deck_size:
        pool = _candidates(session, deck, in_deck, chosen_colors, set(exclude), True, seed, text_model)
        for candidate in pool:
            candidate.score = _score(candidate, set(mechanics), keywords)
            tags[candidate.card.oracle_id] = candidate.tags
        _fill(proposal, rules, group, targets, pool, tags, existing_spells, existing_lands, have, chosen_colors, session)
    if buy_list:
        taken = {pick.card.oracle_id for pick in proposal.picks}
        unowned = _candidates(session, deck, in_deck, chosen_colors, set(exclude) | taken, False, seed, text_model)
        for candidate in unowned:
            candidate.score = _score(candidate, set(mechanics), keywords)
        best = sorted((candidate for candidate in unowned if not is_land(candidate.card)),
                      key=lambda candidate: candidate.score, reverse=True)[:BUY_LIST]
        proposal.buy = [Pick(candidate.card, 1, "buy", round(candidate.score, 3)) for candidate in best]
    return proposal


def _fill(proposal: Proposal, rules, group: str, targets: dict, pool: list[Candidate], tags: dict[str, set[str]],
          existing_spells: list[Card], existing_lands: list[Card], have: int, colors: list[str], session: Session) -> None:
    spells_pool = sorted((candidate for candidate in pool if not is_land(candidate.card)),
                         key=lambda candidate: candidate.score, reverse=True)
    lands_pool = sorted((candidate for candidate in pool if is_land(candidate.card) and not is_basic_land(candidate.card)
                         and land_colors(candidate.card, set(colors)) & set(colors)),
                        key=lambda candidate: popularity(candidate.card), reverse=True)
    estimate = round(land_target(targets, group, NEUTRAL_MANA_VALUE, 0))
    spell_slots = rules.deck_size - max(estimate, len(existing_lands))
    plan = _Plan(rules.deck_size, have, existing_spells,
                 math.floor(spell_slots * EXPENSIVE_SHARE) - sum(1 for card in existing_spells if card.mana_value >= EXPENSIVE))
    spell_room = max(0, spell_slots - len(existing_spells))

    def add_spells(room: int, reason_for) -> int:
        added = 0
        for candidate in spells_pool:
            if added >= room:
                break
            reason = reason_for(candidate)
            if reason is None:
                continue
            added += plan.take(candidate, reason, min(candidate.room, room - added))
        return added

    role_counts = Counter(tag for card in plan.spells for tag in tags.get(card.oracle_id, set()))
    for role, target in targets["roles"].get(group, {}).items():
        needed = max(0, target - role_counts[role])
        taken_now = add_spells(min(needed, spell_room), lambda candidate, role=role: f"role:{role}"
                               if role in candidate.tags and candidate.card.oracle_id not in plan.taken else None)
        spell_room -= taken_now
        role_counts = Counter(tag for card in plan.spells for tag in tags.get(card.oracle_id, set()))
    mechanics = set(proposal.mechanics)
    spell_room -= add_spells(spell_room, lambda candidate: ("mechanic" if candidate.tags & mechanics else "synergy")
                             if candidate.room > 0 else None)

    average = sum(card.mana_value for card in plan.spells) / len(plan.spells) if plan.spells else NEUTRAL_MANA_VALUE
    target = max(0, round(land_target(targets, group, average, cheap_spells(plan.spells, tags, targets))))
    proposal.lands_target = target
    lands_needed = min(plan.room, max(0, target - len(existing_lands)))
    supplied = Counter(color for card in existing_lands for color in land_colors(card, set(colors)) & set(colors))
    own_lands = 0
    for candidate in lands_pool:
        if lands_needed <= 0:
            break
        added = plan.take(candidate, "land", min(candidate.room, lands_needed))
        lands_needed -= added
        own_lands += added
        for color in land_colors(candidate.card, set(colors)) & set(colors):
            supplied[color] += added
    basics = min(lands_needed, plan.room)
    plan.room -= basics
    add_spells(plan.room, lambda candidate: ("mechanic" if candidate.tags & mechanics else "synergy")
               if candidate.room > 0 else None)
    basics += plan.room
    plan.room = 0
    plan.picks.extend(_basics(session, plan.spells, colors, supplied, basics, max(target, len(existing_lands) + own_lands + basics)))
    proposal.picks = plan.picks


def _basics(session: Session, spells: list[Card], colors: list[str], supplied: Counter, count: int,
            lands_total: int) -> list[Pick]:
    """
    `count` basic lands. Each colour should hold its share of all `lands_total` lands by its mana
    symbols among the spells; what the deck's lands and the proposed own lands already supply
    counts against that share. Wastes for a colourless deck. Raises `BuildRejected` when the card data lacks a needed basic land.
    """
    if count <= 0:
        return []
    demand = Counter()
    for card in spells:
        for color, amount in pips(card).items():
            if color in colors:
                demand[color] += amount
    if not colors:
        names = {WASTES: 1.0}
    else:
        if not demand:
            demand = Counter({color: 1 for color in colors})
        total = sum(demand.values())
        names = {BASICS[color]: max(0.01, lands_total * demand[color] / total - supplied[color]) for color in demand}
    cards = {card.name: card for card in session.scalars(select(Card).where(Card.name.in_(names)))}
    if set(names) - set(cards):
        raise BuildRejected("builder.basicsMissing")
    weight = sum(names.values())
    shares = {name: count * value / weight for name, value in names.items()}
    quantities = {name: math.floor(share) for name, share in shares.items()}
    for name in sorted(shares, key=lambda name: shares[name] - quantities[name], reverse=True)[:count - sum(quantities.values())]:
        quantities[name] += 1
    return [Pick(cards[name], quantity, "basic", 0.0) for name, quantity in quantities.items() if quantity]
