import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from db.collection import CollectionEntry
from db.engine import SessionFactory
from services.card_data import sync_cards
from services.sort_plans import apply_placement, plan_bin_for
from services.sorting import (REST_BIN, REVIEW_BIN, CardFacts, ColoursCondition, FoilCondition, ManaValueCondition, PlanBin,
                              PriceCondition, RarityCondition, Rule, SetCondition, SortedCard, TypeCondition, choose_bin)
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import LLANOWAR, SOL_RING, FakeScryfall

ELVES_EN = "66666666-6666-6666-6666-666666666666"


def facts(**changes) -> CardFacts:
    base = dict(colours=frozenset({"G"}), identity=frozenset({"G"}), type_line="Creature — Elf Druid", mana_value=1.0,
                rarity="common", set_code="m19", price=Decimal("0.20"), foil=False, owned=1)
    return CardFacts(**(base | changes))


def counted() -> SortedCard:
    return SortedCard(review=False, card={"oracle_id": LLANOWAR})


class RuleTest(unittest.TestCase):
    def test_the_first_rule_bin_whose_rule_matches_wins_and_the_rest_takes_what_none_takes(self):
        bins = {1: PlanBin(rules=[Rule(conditions=[TypeCondition(kind="type", word="land")])]),
                2: PlanBin(rules=[Rule(conditions=[ColoursCondition(kind="colours", mode="includes", colours=["G"])])]),
                3: PlanBin(rules=[Rule(conditions=[TypeCondition(kind="type", word="creature")])])}
        self.assertEqual(2, choose_bin(counted(), bins, facts()))
        self.assertEqual(REST_BIN, choose_bin(counted(), bins, facts(colours=frozenset(), type_line="Artifact")))
        self.assertEqual(REVIEW_BIN, choose_bin(SortedCard(review=True, card=None), bins, facts()))

    def test_conditions_of_a_rule_must_all_hold_and_any_rule_of_a_bin_is_enough(self):
        cheap_green = Rule(conditions=[ColoursCondition(kind="colours", mode="exact", colours=["G"]),
                                       PriceCondition(kind="price", max=1)])
        expensive = Rule(conditions=[PriceCondition(kind="price", min=10)])
        bins = {1: PlanBin(rules=[cheap_green, expensive])}
        self.assertEqual(1, choose_bin(counted(), bins, facts()))
        self.assertEqual(REST_BIN, choose_bin(counted(), bins, facts(price=Decimal("2"))))
        self.assertEqual(1, choose_bin(counted(), bins, facts(colours=frozenset({"U"}), price=Decimal("12"))))
        self.assertEqual(REST_BIN, choose_bin(counted(), bins, facts(price=None)))

    def test_colour_modes(self):
        def matches(mode, wanted, card_colours):
            return choose_bin(counted(), {1: PlanBin(rules=[Rule(conditions=[ColoursCondition(
                kind="colours", mode=mode, colours=wanted)])])}, facts(colours=frozenset(card_colours))) == 1

        self.assertTrue(matches("colourless", [], ""))
        self.assertTrue(matches("multicoloured", [], "GW"))
        self.assertFalse(matches("exact", ["G"], "GW"))
        self.assertTrue(matches("includes", ["G"], "GW"))


class MoreRuleTest(unittest.TestCase):
    def matches(self, condition, **card) -> bool:
        return choose_bin(counted(), {1: PlanBin(rules=[Rule(conditions=[condition])])}, facts(**card)) == 1

    def test_rarity_set_and_mana_value(self):
        self.assertTrue(self.matches(RarityCondition(kind="rarity", rarities=["common"])))
        self.assertFalse(self.matches(RarityCondition(kind="rarity", rarities=["rare"])))
        self.assertFalse(self.matches(RarityCondition(kind="rarity", rarities=["common"]), rarity=None))
        self.assertTrue(self.matches(SetCondition(kind="set", sets=["M19"])))
        self.assertFalse(self.matches(SetCondition(kind="set", sets=["dom"]), set_code=None))
        self.assertTrue(self.matches(ManaValueCondition(kind="mana_value", min=1, max=1)))
        self.assertFalse(self.matches(ManaValueCondition(kind="mana_value", min=2)))

    def test_identity_and_foil(self):
        identity = ColoursCondition(kind="colours", mode="exact", colours=["G", "U"], identity=True)
        self.assertTrue(self.matches(identity, identity=frozenset({"G", "U"})))
        self.assertFalse(self.matches(identity))
        self.assertTrue(self.matches(FoilCondition(kind="foil"), foil=True))
        self.assertFalse(self.matches(FoilCondition(kind="foil")))


class PlanApiTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        self.alice_id = make_user("alice")
        make_user("bob")
        self.alice = signed_in("alice")
        self.bob = signed_in("bob")
        self.box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        self.binder = self.alice.post("/api/locations", json={"name": "Binder"}).json()["id"]

    def tearDown(self):
        self.alice.close()
        self.bob.close()
        super().tearDown()

    def plan(self, bins: dict, client=None):
        return (client or self.alice).post("/api/sort-plans", json={"name": "Bulk", "bins": bins})

    def test_plans_are_stored_listed_replaced_and_deleted_per_user(self):
        created = self.plan({"1": {"label": "Grün", "rules": [{"conditions": [
            {"kind": "colours", "mode": "includes", "colours": ["G"]}]}]}, "5": {"location_id": self.box}})
        self.assertEqual(201, created.status_code, created.text)
        plan = created.json()
        self.assertEqual(6, len(plan["bins"]))
        self.assertEqual(("Grün", self.box), (plan["bins"][1]["label"], plan["bins"][5]["location_id"]))
        self.assertEqual([], self.bob.get("/api/sort-plans").json())
        replaced = self.alice.put(f"/api/sort-plans/{plan['id']}", json={"name": "Neu", "bins": {}}).json()
        self.assertEqual(("Neu", []), (replaced["name"], replaced["bins"][1]["rules"]))
        self.assertEqual(404, self.bob.delete(f"/api/sort-plans/{plan['id']}").status_code)
        self.assertEqual(204, self.alice.delete(f"/api/sort-plans/{plan['id']}").status_code)
        self.assertEqual([], self.alice.get("/api/sort-plans").json())

    def test_plans_refuse_rules_on_fixed_bins_foreign_targets_and_unknown_kinds(self):
        theirs = self.bob.post("/api/locations", json={"name": "Bob's"}).json()["id"]
        rule = {"conditions": [{"kind": "type", "word": "Land"}]}
        for bins in ({"0": {"rules": [rule]}}, {"5": {"rules": [rule]}}, {"1": {"location_id": theirs}},
                     {"1": {"rules": [{"conditions": [{"kind": "location", "location_id": theirs}]}]}},
                     {"1": {"rules": [{"conditions": [{"kind": "moon_phase"}]}]}}, {"7": {}}):
            self.assertEqual(422, self.plan(bins).status_code, bins)

    def place(self, plan_id, card) -> int:
        with SessionFactory.begin() as session:
            placement = plan_bin_for(session, self.alice_id, plan_id, card)
            apply_placement(session, self.alice_id, placement, card)
            return placement.bin

    def entry(self, location_id, quantity, printing_id=ELVES_EN) -> int:
        with SessionFactory.begin() as session:
            entry = CollectionEntry(user_id=self.alice_id, oracle_id=LLANOWAR, location_id=location_id,
                                    printing_id=printing_id, foil=False, quantity=quantity)
            session.add(entry)
            session.flush()
            return entry.id

    def locations(self) -> set[tuple[int | None, int]]:
        return {(entry["location_id"], entry["quantity"]) for entry in self.alice.get("/api/collection").json()["entries"]}

    def test_a_card_sorted_into_a_bin_with_a_location_moves_there_and_rules_see_the_collection(self):
        plan = self.plan({"1": {"location_id": self.binder, "rules": [{"conditions": [
            {"kind": "duplicates", "more_than": 1}]}]},
            "2": {"rules": [{"conditions": [{"kind": "location", "location_id": self.box}]}]}}).json()
        first = self.entry(self.box, 1)
        card = SortedCard(review=False, card={"oracle_id": LLANOWAR}, entry_id=first, printing_id=ELVES_EN)
        self.assertEqual(REST_BIN, self.place(plan["id"], card))
        with SessionFactory.begin() as session:
            session.get(CollectionEntry, first).quantity = 2
        self.assertEqual(1, self.place(plan["id"], card))
        self.assertEqual({(self.box, 1), (self.binder, 1)}, self.locations())

    def test_a_single_copy_moves_whole_and_merges_into_what_lies_at_the_bin_location(self):
        plan = self.plan({"5": {"location_id": self.binder}}).json()
        self.entry(self.binder, 2)
        single = self.entry(self.box, 1)
        self.place(plan["id"], SortedCard(review=False, card={"oracle_id": LLANOWAR}, entry_id=single, printing_id=ELVES_EN))
        self.assertEqual({(self.binder, 3)}, self.locations())

    def test_cards_booked_into_a_deck_and_cards_to_review_stay_where_the_scan_put_them(self):
        plan = self.plan({"0": {"location_id": self.binder}, "5": {"location_id": self.binder}}).json()
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()["id"]
        booked = self.entry(self.box, 1)
        self.place(plan["id"], SortedCard(review=False, card={"oracle_id": LLANOWAR}, entry_id=booked, deck_id=deck))
        self.assertEqual(REVIEW_BIN, self.place(plan["id"], SortedCard(review=True, card=None)))
        self.assertEqual({(self.box, 1)}, self.locations())

    def test_a_deck_check_rule_takes_the_cards_the_check_still_needs_and_ticks_them(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()["id"]
        self.alice.put(f"/api/decks/{deck}/cards", json={"oracle_id": LLANOWAR, "board": "main", "quantity": 1})
        check = self.alice.post(f"/api/decks/{deck}/checks", json={"include_side": False}).json()["id"]
        plan = self.plan({"1": {"rules": [{"conditions": [{"kind": "deck_check", "check_id": check}]}]},
                          "2": {"rules": [{"conditions": [{"kind": "deck", "deck_id": deck}]}]}}).json()
        card = SortedCard(review=False, card={"oracle_id": LLANOWAR})
        self.assertEqual(1, self.place(plan["id"], card))
        self.assertEqual(2, self.place(plan["id"], card))
        self.assertEqual(REST_BIN, self.place(plan["id"], SortedCard(review=False, card={"oracle_id": SOL_RING})))
        self.assertEqual((1, 0), self.scanned(check))

    def scanned(self, check: int) -> tuple[int, int]:
        result = self.alice.get(f"/api/checks/{check}").json()
        elves = next(line for line in result["lines"] if line["card"]["oracle_id"] == LLANOWAR)
        return elves["scanned"], elves["missing"]

    def test_a_copy_the_scan_ticked_for_the_check_still_goes_to_its_bin_and_is_not_ticked_twice(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()["id"]
        self.alice.put(f"/api/decks/{deck}/cards", json={"oracle_id": LLANOWAR, "board": "main", "quantity": 1})
        check = self.alice.post(f"/api/decks/{deck}/checks", json={"include_side": False}).json()["id"]
        plan = self.plan({"1": {"rules": [{"conditions": [{"kind": "deck_check", "check_id": check}]}]}}).json()
        self.alice.post(f"/api/checks/{check}/ticks", json={"oracle_id": LLANOWAR})
        ticked = SortedCard(review=False, card={"oracle_id": LLANOWAR}, ticked_check_id=check)
        self.assertEqual(1, self.place(plan["id"], ticked))
        self.assertEqual((1, 0), self.scanned(check))
        self.alice.post(f"/api/checks/{check}/finish")
        self.assertEqual(REST_BIN, self.place(plan["id"], SortedCard(review=False, card={"oracle_id": LLANOWAR})))

    def test_a_foreign_or_missing_plan_falls_back_to_the_default_bins(self):
        bobs = self.plan({"1": {"rules": [{"conditions": [{"kind": "type", "word": "Creature"}]}]}}, self.bob).json()
        card = SortedCard(review=False, card={"oracle_id": LLANOWAR})
        self.assertEqual(REST_BIN, self.place(bobs["id"], card))
        self.assertEqual(REST_BIN, self.place(999999, card))

    def test_a_picked_review_card_learns_the_bin_it_belonged_in_without_booking(self):
        plan = self.plan({"2": {"label": "Kreaturen", "location_id": self.binder, "rules": [{"conditions": [
            {"kind": "type", "word": "Creature"}]}]}}).json()
        placed = self.alice.post(f"/api/sort-plans/{plan['id']}/placement", json={"oracle_id": LLANOWAR}).json()
        self.assertEqual({"bin": 2, "label": "Kreaturen", "location_id": self.binder}, placed)
        self.assertEqual(404, self.bob.post(f"/api/sort-plans/{plan['id']}/placement", json={"oracle_id": LLANOWAR}).status_code)
        self.assertEqual(set(), self.locations())

    def test_a_picked_review_card_counts_as_the_copy_it_will_be_for_duplicates(self):
        plan = self.plan({"1": {"rules": [{"conditions": [{"kind": "duplicates", "more_than": 1}]}]}}).json()
        self.entry(self.box, 1)
        placed = self.alice.post(f"/api/sort-plans/{plan['id']}/placement", json={"oracle_id": LLANOWAR}).json()
        self.assertEqual(1, placed["bin"])

    def test_prices_take_the_foil_price_for_foils_and_the_card_price_without_a_printing(self):
        plan = self.plan({"1": {"rules": [{"conditions": [{"kind": "price", "min": 0.5, "max": 1}]}]},
                          "2": {"rules": [{"conditions": [{"kind": "price", "max": 0.3}]}]}}).json()
        self.assertEqual(2, self.place(plan["id"], SortedCard(review=False, card={"oracle_id": LLANOWAR}, printing_id=ELVES_EN)))
        self.assertEqual(1, self.place(plan["id"], SortedCard(review=False, card={"oracle_id": LLANOWAR}, printing_id=ELVES_EN,
                                                              foil=True)))
        self.assertEqual(2, self.place(plan["id"], SortedCard(review=False, card={"oracle_id": LLANOWAR})))

    def test_bounds_and_names_are_checked(self):
        for condition in ({"kind": "price", "min": 5, "max": 1}, {"kind": "colours", "mode": "includes", "colours": []},
                          {"kind": "mana_value", "max": 1e9}):
            self.assertEqual(422, self.plan({"1": {"rules": [{"conditions": [condition]}]}}).status_code, condition)
        self.assertEqual(422, self.alice.post("/api/sort-plans", json={"name": "  ", "bins": {}}).status_code)
