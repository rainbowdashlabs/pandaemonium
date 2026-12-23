from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db.cards import Card, Printing
from db.collection import CollectionEntry
from db.decks import Deck, DeckCard
from db.sort_plans import SortPlan, SortPlanBin
from services.captures import relink_capture
from services.collection import CollectionRejected, add_cards, change_entry, own_entry, own_location
from services.deck_checks import CheckRejected, check_result, own_check, running_check, tick
from services.decks import DeckRejected, own_deck
from services.sorting import (BINS, REST_BIN, REVIEW_BIN, RULE_BINS, CardFacts, DeckCheckCondition, DeckCondition,
                              LocationCondition, PlanBin, SortedCard, choose_bin, needed_checks, rule_matches)


class PlanRejected(ValueError):
    """A plan that cannot be stored: not the user's, or naming another user's location, deck or check."""


@dataclass(frozen=True)
class Placement:
    """
    Where a card goes by a plan: its bin, the bin's location (none keeps the scan's), and the deck
    check a matching rule of that bin sorts it for, if any.
    """

    bin: int
    location_id: int | None = None
    check_id: int | None = None


@dataclass(frozen=True)
class Placed:
    """What sorting a card into its bin did: the entry that holds the copy now and its location, and the check it counted for."""

    entry_id: int | None
    location_id: int | None
    check_id: int | None


def own_plan(session: Session, user_id: int, plan_id: int) -> SortPlan:
    """The user's plan of this id; other users' plans count as missing."""
    plan = session.get(SortPlan, plan_id)
    if plan is None or plan.user_id != user_id:
        raise PlanRejected("plan.notFound")
    return plan


def plan_bins(session: Session, plan: SortPlan) -> dict[int, PlanBin]:
    """The plan's bins by number, read back into their rule models."""
    rows = session.scalars(select(SortPlanBin).where(SortPlanBin.plan_id == plan.id))
    return {row.bin: PlanBin(label=row.label, location_id=row.location_id, rules=row.rules) for row in rows}


def _check_ownership(session: Session, user_id: int, bins: dict[int, PlanBin]) -> None:
    """
    Refuses bins that name a location, deck or check that is not the user's (also one deleted since),
    and rules on the review and rest bins.
    """
    for bin_index, plan_bin in bins.items():
        if not 0 <= bin_index < BINS:
            raise PlanRejected("plan.bin")
        if bin_index in (REVIEW_BIN, REST_BIN) and plan_bin.rules:
            raise PlanRejected("plan.fixedBin")
        try:
            own_location(session, user_id, plan_bin.location_id)
            for rule in plan_bin.rules:
                for condition in rule.conditions:
                    if isinstance(condition, LocationCondition):
                        own_location(session, user_id, condition.location_id)
                    elif isinstance(condition, DeckCondition):
                        own_deck(session, user_id, condition.deck_id)
                    elif isinstance(condition, DeckCheckCondition):
                        own_check(session, user_id, condition.check_id)
        except (CollectionRejected, CheckRejected, DeckRejected) as rejected:
            raise PlanRejected(str(rejected)) from rejected


def save_plan(session: Session, user_id: int, name: str, bins: dict[int, PlanBin], plan_id: int | None = None) -> SortPlan:
    """Creates a plan, or replaces the name and every bin of the user's plan `plan_id`."""
    _check_ownership(session, user_id, bins)
    now = datetime.now(UTC)
    if plan_id is None:
        plan = SortPlan(user_id=user_id, name=name, created_at=now, updated_at=now)
        session.add(plan)
        session.flush()
    else:
        plan = own_plan(session, user_id, plan_id)
        plan.name, plan.updated_at = name, now
        session.execute(delete(SortPlanBin).where(SortPlanBin.plan_id == plan.id))
    for bin_index, plan_bin in sorted(bins.items()):
        session.add(SortPlanBin(plan_id=plan.id, bin=bin_index, label=plan_bin.label, location_id=plan_bin.location_id,
                                rules=[rule.model_dump() for rule in plan_bin.rules]))
    session.flush()
    return plan


def user_plans(session: Session, user_id: int) -> list[SortPlan]:
    return list(session.scalars(select(SortPlan).where(SortPlan.user_id == user_id).order_by(SortPlan.name)))


def _needs(session: Session, user_id: int, check_id: int, oracle_id: str, ticked_check_id: int | None) -> bool:
    """
    Whether a running check still needs a copy of the card. A copy the scan has just ticked for this
    check does not count against it, as it is the copy being sorted.
    """
    try:
        check = running_check(session, user_id, check_id)
    except CheckRejected:
        return False
    line = next((line for line in check_result(session, check).lines if line.card.oracle_id == oracle_id), None)
    if line is None:
        return False
    scanned = line.scanned - 1 if ticked_check_id == check_id else line.scanned
    return scanned < line.expected


def card_facts(session: Session, user_id: int, card: SortedCard, checks: set[int]) -> CardFacts | None:
    """What the rules need to know of a card, or None for a card the database does not know."""
    oracle_id = (card.card or {}).get("oracle_id")
    known = session.get(Card, oracle_id) if oracle_id else None
    if known is None:
        return None
    printing_id = card.printing_id or (card.card or {}).get("printing_id")
    printing = session.get(Printing, printing_id) if printing_id else None
    copies = session.execute(select(CollectionEntry.id, CollectionEntry.location_id, CollectionEntry.quantity)
                             .where(CollectionEntry.user_id == user_id, CollectionEntry.oracle_id == oracle_id)).all()
    at_locations: dict[int, int] = {}
    for entry_id, location_id, quantity in copies:
        others = quantity - 1 if entry_id == card.entry_id else quantity
        if location_id is not None:
            at_locations[location_id] = at_locations.get(location_id, 0) + others
    decks = frozenset(session.scalars(select(DeckCard.deck_id).join(Deck, Deck.id == DeckCard.deck_id)
                                      .where(DeckCard.oracle_id == oracle_id, Deck.user_id == user_id)))
    needed = frozenset(check_id for check_id in checks if _needs(session, user_id, check_id, oracle_id, card.ticked_check_id))
    price = None
    if printing is not None:
        price = printing.price_eur_foil if card.foil else printing.price_eur
    if price is None and not card.foil:
        price = known.price_eur
    return CardFacts(colours=frozenset(known.colors), identity=frozenset(known.color_identity), type_line=known.type_line,
                     mana_value=known.mana_value, rarity=printing.rarity if printing else None,
                     set_code=printing.set_code if printing else None, price=price, foil=card.foil,
                     owned=sum(quantity for _, _, quantity in copies) + (0 if card.booked else 1), at_locations=at_locations,
                     in_decks=decks, needed_by_checks=needed)


def plan_bin_for(session: Session, user_id: int, plan_id: int | None, card: SortedCard) -> Placement:
    """
    Where a card goes by the plan (the default bins without one or for a plan no longer there),
    without touching the collection. A card to review goes to the review bin; for one picked by hand
    later, the same evaluation with the picked card tells the bin it belonged in.
    """
    plan = session.get(SortPlan, plan_id) if plan_id is not None else None
    if plan is None or plan.user_id != user_id:
        return Placement(choose_bin(card))
    bins = plan_bins(session, plan)
    rules = [rule for bin_index in RULE_BINS for rule in bins.get(bin_index, PlanBin()).rules]
    facts = None if card.review else card_facts(session, user_id, card, needed_checks(rules))
    bin_index = choose_bin(card, bins, facts)
    chosen = bins.get(bin_index, PlanBin())
    check_id = None
    if facts is not None:
        check_id = next((condition.check_id for rule in chosen.rules if rule_matches(rule, facts)
                         for condition in rule.conditions
                         if isinstance(condition, DeckCheckCondition) and condition.check_id in facts.needed_by_checks),
                        None)
    return Placement(bin_index, chosen.location_id, check_id)


def _move_one_copy(session: Session, user_id: int, entry_id: int, location_id: int) -> int:
    """Moves the one copy just booked into an entry over to the location, merging with what lies there; returns its entry now."""
    entry = own_entry(session, user_id, entry_id)
    if entry.location_id == location_id:
        return entry.id
    if entry.quantity <= 1:
        return change_entry(session, entry, None, location_id, move=True).id
    entry.quantity -= 1
    entry.updated_at = datetime.now(UTC)
    return add_cards(session, user_id, entry.oracle_id, 1, location_id, entry.printing_id, entry.foil).id


def apply_placement(session: Session, user_id: int, placement: Placement, card: SortedCard) -> Placed:
    """
    What sorting a card into its bin does to the collection, once it lies there: a card counted into
    the collection (not into a deck) moves one copy to the bin's location; a card sorted by a
    deck-check rule counts for that check, unless the scan already counted it for one.
    """
    entry_id = card.entry_id
    location_id = None
    if placement.location_id is not None and card.entry_id is not None and card.deck_id is None:
        try:
            entry_id = _move_one_copy(session, user_id, card.entry_id, placement.location_id)
            location_id = placement.location_id
            if card.capture_id:
                relink_capture(session, user_id, card.capture_id, entry_id)
        except CollectionRejected:
            pass
    check_id = None
    if placement.check_id is not None and not card.ticked and card.card:
        try:
            tick(session, running_check(session, user_id, placement.check_id), card.card["oracle_id"], card.printing_id)
            check_id = placement.check_id
        except CheckRejected:
            pass
    return Placed(entry_id, location_id, check_id)


def plan_view(session: Session, plan: SortPlan) -> dict:
    bins = plan_bins(session, plan)
    return {"id": plan.id, "name": plan.name, "updated_at": plan.updated_at.isoformat(),
            "bins": [{"bin": index, **(bins[index].model_dump() if index in bins else PlanBin().model_dump())}
                     for index in range(BINS)]}
