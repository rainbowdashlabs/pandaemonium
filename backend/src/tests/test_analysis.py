import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from db.cards import Card, CardTag
from db.engine import SessionFactory
from services.analysis import TARGETS_FILE, analyse, load_targets, pips
from services.card_data import sync_cards
from services.deck_rules import DeckLine
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import DELVER, LLANOWAR, SOL_RING, FakeScryfall

TARGETS = load_targets()


def card(name: str, cost: str = "", value: float = 0, type_line: str = "Instant", produced: tuple[str, ...] = (),
         identity: tuple[str, ...] = (), text: str = "") -> Card:
    return Card(oracle_id=name, name=name, mana_cost=cost, mana_value=value, type_line=type_line,
                produced_mana=list(produced), color_identity=list(identity), keywords=[], oracle_text=text, legalities={})


FOREST = card("Forest", type_line="Basic Land — Forest", produced=("G",))
ISLAND = card("Island", type_line="Basic Land — Island", produced=("U",))


def checks(analysis) -> dict[str, tuple[str, dict]]:
    return {f"{check.code}:{check.params.get('role') or check.params.get('color') or ''}": (check.status, check.params)
            for check in analysis.checks}


class AnalysisTest(unittest.TestCase):
    def test_curve_average_and_pips(self):
        lines = [DeckLine(card("Bear", "{1}{G}", 2), "main", 4), DeckLine(card("Giant", "{4}{G}{G}", 6), "main", 2),
                 DeckLine(card("Huge", "{9}", 9), "main", 1), DeckLine(card("Side", "{R}", 1), "side", 3),
                 DeckLine(FOREST, "main", 10)]
        result = analyse("modern", lines, {}, [], TARGETS)
        self.assertEqual({0: 0, 1: 0, 2: 4, 3: 0, 4: 0, 5: 0, 6: 2, 7: 1}, result.curve)
        self.assertEqual(round((8 + 12 + 9) / 7, 2), result.average_mana_value)
        self.assertEqual((10, 7), (result.lands, result.spells))
        self.assertEqual({"G": 8}, result.pips)
        self.assertEqual({"G": 1, "W": 1, "U": 1}, dict(pips(card("Hybrid", "{G/W}{2/U}"))))

    def test_pips_of_split_phyrexian_and_colourless_costs(self):
        self.assertEqual({"R": 1, "U": 1}, dict(pips(card("Fire // Ice", "{1}{R} // {1}{U}"))))
        self.assertEqual({"G": 1}, dict(pips(card("Gut", "{G/P}{G}"))))
        self.assertEqual({"C": 2}, dict(pips(card("Eldrazi", "{8}{C}{C}"))))

    def test_land_count_follows_karsten(self):
        spells = [DeckLine(card(f"Spell {index}", "{2}{U}", 3), "main", 1) for index in range(63)]
        few = analyse("commander", [*spells, DeckLine(ISLAND, "main", 30)], {}, [], TARGETS)
        land = checks(few)["analysis.lands.few:"]
        self.assertEqual(("bad", 41), (land[0], land[1]["target"]))
        right = analyse("commander", [*spells, DeckLine(ISLAND, "main", 41)], {}, [], TARGETS)
        self.assertEqual("ok", checks(right)["analysis.lands.ok:"][0])
        cheap = {f"Spell {index}": {"ramp"} for index in range(63)}
        cheaper = analyse("commander", [DeckLine(card(f"Spell {index}", "{1}{U}", 2), "main", 1) for index in range(63)]
                          + [DeckLine(ISLAND, "main", 20)], cheap, [], TARGETS)
        self.assertEqual(("ok", 20), (checks(cheaper)["analysis.lands.ok:"][0], checks(cheaper)["analysis.lands.ok:"][1]["target"]))

    def test_sources_follow_karstens_table_by_pips_and_turn(self):
        lines = [DeckLine(card("Counter", "{U}{U}", 2), "main", 1), DeckLine(card("Growth", "{1}{G}", 2), "main", 1),
                 DeckLine(FOREST, "main", 22), DeckLine(ISLAND, "main", 5)]
        found = checks(analyse("commander", lines, {}, [], TARGETS))
        self.assertEqual(("ok", 22, 21), (found["analysis.sources:G"][0], found["analysis.sources:G"][1]["sources"],
                                           found["analysis.sources:G"][1]["target"]))
        self.assertEqual(("bad", 32), (found["analysis.sources:U"][0], found["analysis.sources:U"][1]["target"]))
        modern = checks(analyse("modern", [DeckLine(card("Big", "{3}{G}{G}{G}", 6), "main", 1), DeckLine(FOREST, "main", 15)],
                                {}, [], TARGETS))
        self.assertEqual(("warn", 18), (modern["analysis.sources:G"][0], modern["analysis.sources:G"][1]["target"]))

    def test_fetch_lands_count_as_sources_of_what_they_find(self):
        delta = card("Polluted Delta", type_line="Land",
                     text="{T}, Pay 1 life, Sacrifice Polluted Delta: Search your library for an Island or Swamp card, put it onto the battlefield.")
        wilds = card("Evolving Wilds", type_line="Land",
                     text="{T}, Sacrifice Evolving Wilds: Search your library for a basic land card, put it onto the battlefield tapped.")
        lines = [DeckLine(card("Bolt", "{R}", 1), "main", 1), DeckLine(card("Thought", "{U}", 1), "main", 1),
                 DeckLine(delta, "main", 1), DeckLine(wilds, "main", 1)]
        result = analyse("modern", lines, {}, [], TARGETS)
        self.assertEqual({"U": 2, "R": 1, "B": 1}, {color: count for color, count in result.sources.items() if count})
        verge = card("Krosan Verge", type_line="Land",
                     text="{2}, {T}, Sacrifice Krosan Verge: Search your library for a Forest card and a Plains card, put them onto the battlefield tapped.")
        both = analyse("modern", [DeckLine(card("Bear", "{G}{W}", 2), "main", 1), DeckLine(verge, "main", 1)], {}, [], TARGETS)
        self.assertEqual({"W": 1, "G": 1}, {color: count for color, count in both.sources.items() if count})

    def test_roles_and_synergy(self):
        lines = [DeckLine(card("Growth", "{1}{G}", 2), "main", 1), DeckLine(card("Token", "{2}{G}", 3), "main", 1),
                 DeckLine(card("Other", "{2}{G}", 3), "main", 1), DeckLine(FOREST, "main", 20)]
        tags = {"Growth": {"ramp"}, "Token": {"tokens", "removal"}}
        result = analyse("commander", lines, tags, ["tokens", "counters"], TARGETS)
        found = checks(result)
        self.assertEqual(("bad", 1), (found["analysis.role:ramp"][0], found["analysis.role:ramp"][1]["count"]))
        self.assertEqual({"ramp": 1, "draw": 0, "removal": 1, "board-wipe": 0}, result.roles)
        synergy = next(check for check in result.checks if check.code == "analysis.synergy.share")
        self.assertEqual(("ok", 33, ("tokens", "counters")), (synergy.status, synergy.params["share"], synergy.tags))
        self.assertEqual("analysis.synergy.none", analyse("commander", lines, tags, [], TARGETS).checks[-1].code)

    def test_warnings_between_fine_and_bad(self):
        spells = [DeckLine(card(f"Spell {index}", "{2}", 3), "main", 1) for index in range(36)]
        many = checks(analyse("modern", [*spells, DeckLine(ISLAND, "main", 30)], {}, [], TARGETS))
        self.assertEqual("bad", many["analysis.lands.many:"][0])
        close = checks(analyse("modern", [*spells, DeckLine(ISLAND, "main", 23)], {}, [], TARGETS))
        self.assertEqual("warn", close["analysis.lands.few:"][0])
        removal = {f"Spell {index}": {"removal"} for index in range(4)}
        self.assertEqual("warn", checks(analyse("modern", spells, removal, [], TARGETS))["analysis.role:removal"][0])

    def test_roles_from_the_config_count_any_tag(self):
        targets = load_targets()
        targets["roles"]["constructed"] = {"tutor": 1}
        result = analyse("modern", [DeckLine(card("Tutor", "{1}{B}", 2), "main", 1)], {"Tutor": {"tutor"}}, [], targets)
        self.assertEqual({"tutor": 1}, result.roles)

    def test_a_targets_file_lacking_a_key_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "targets.toml"
            path.write_text(TARGETS_FILE.read_text().replace("commander_scale = 1.6\n", ""))
            with self.assertRaises(ValueError):
                load_targets(path)
            path.write_text(TARGETS_FILE.read_text().replace("ramp = 10", "ramp = 12"))
            self.assertEqual(12, load_targets(path)["roles"]["commander"]["ramp"])

    def test_constructed_decks_only_check_removal(self):
        result = analyse("modern", [DeckLine(card("Bolt", "{R}", 1), "main", 4)], {"Bolt": {"removal"}}, [], TARGETS)
        self.assertEqual(["removal"], [check.params["role"] for check in result.checks if check.code == "analysis.role"])

    def test_an_empty_deck_has_no_land_target(self):
        self.assertEqual("analysis.lands.noSpells", analyse("modern", [], {}, [], TARGETS).checks[0].code)


class AnalysisApiTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        with SessionFactory.begin() as session:
            session.add_all([CardTag(oracle_id=SOL_RING, tag="ramp"), CardTag(oracle_id=LLANOWAR, tag="ramp"),
                             CardTag(oracle_id=DELVER, tag="ramp")])
        make_user("alice")
        make_user("bob")
        self.alice = signed_in("alice")

    def tearDown(self):
        self.alice.close()
        super().tearDown()

    def test_suggestions_come_from_free_copies_in_the_deck_colours(self):
        for oracle_id in (SOL_RING, LLANOWAR, DELVER):
            self.alice.post("/api/collection", json={"oracle_id": oracle_id, "quantity": 1})
        with signed_in("bob") as bob:
            bob.post("/api/collection", json={"oracle_id": SOL_RING, "quantity": 5})
        other = self.alice.post("/api/decks", json={"name": "Other", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{other['id']}/cards", json={"oracle_id": SOL_RING, "board": "main", "quantity": 1})
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": LLANOWAR, "board": "commander", "quantity": 1})
        analysis = self.alice.get(f"/api/decks/{deck['id']}/analysis").json()
        ramp = next(check for check in analysis["checks"] if check["params"].get("role") == "ramp")
        self.assertEqual("bad", ramp["status"])
        self.assertEqual([], [card["name"] for card in ramp["suggestions"]])
        self.alice.put(f"/api/decks/{other['id']}/cards", json={"oracle_id": SOL_RING, "board": "maybe", "quantity": 1})
        self.alice.put(f"/api/decks/{other['id']}/cards", json={"oracle_id": SOL_RING, "board": "main", "quantity": 0})
        ramp = next(check for check in self.alice.get(f"/api/decks/{deck['id']}/analysis").json()["checks"]
                    if check["params"].get("role") == "ramp")
        self.assertEqual(["Sol Ring"], [card["name"] for card in ramp["suggestions"]])
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": SOL_RING, "board": "side", "quantity": 1})
        ramp = next(check for check in self.alice.get(f"/api/decks/{deck['id']}/analysis").json()["checks"]
                    if check["params"].get("role") == "ramp")
        self.assertEqual([], [card["name"] for card in ramp["suggestions"]])
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": SOL_RING, "board": "side", "quantity": 0})
        self.alice.delete(f"/api/decks/{other['id']}")
        ramp = next(check for check in self.alice.get(f"/api/decks/{deck['id']}/analysis").json()["checks"]
                    if check["params"].get("role") == "ramp")
        self.assertEqual(["Sol Ring"], [card["name"] for card in ramp["suggestions"]])

    def test_cards_not_legal_in_the_format_are_not_suggested(self):
        with SessionFactory.begin() as session:
            session.get(Card, SOL_RING).legalities = {"commander": "banned"}
        self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "quantity": 1})
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": LLANOWAR, "board": "commander", "quantity": 1})
        ramp = next(check for check in self.alice.get(f"/api/decks/{deck['id']}/analysis").json()["checks"]
                    if check["params"].get("role") == "ramp")
        self.assertEqual([], ramp["suggestions"])

    def test_ownership_is_one_of_the_checks(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": LLANOWAR, "board": "main", "quantity": 2})
        check = next(check for check in self.alice.get(f"/api/decks/{deck['id']}/analysis").json()["checks"]
                     if check["code"] == "analysis.ownership")
        self.assertEqual(("bad", 1, 0), (check["status"], check["params"]["missing"], check["params"]["shared"]))
        self.alice.post("/api/collection", json={"oracle_id": LLANOWAR, "quantity": 2})
        check = next(check for check in self.alice.get(f"/api/decks/{deck['id']}/analysis").json()["checks"]
                     if check["code"] == "analysis.ownership")
        self.assertEqual("ok", check["status"])

    def test_basic_lands_count_as_at_hand(self):
        with SessionFactory.begin() as session:
            session.add(Card(oracle_id="00000000-0000-4000-8000-000000009999", name="Forest", layout="normal",
                             mana_cost="", mana_value=0, type_line="Basic Land — Forest", oracle_text="", colors=[],
                             color_identity=["G"], keywords=[], produced_mana=["G"], legalities={"modern": "legal"},
                             updated_at=datetime.now(UTC)))
        self.alice.post("/api/collection", json={"oracle_id": LLANOWAR, "quantity": 1})
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": LLANOWAR, "board": "main", "quantity": 1})
        self.alice.put(f"/api/decks/{deck['id']}/cards",
                       json={"oracle_id": "00000000-0000-4000-8000-000000009999", "board": "main", "quantity": 20})
        check = next(check for check in self.alice.get(f"/api/decks/{deck['id']}/analysis").json()["checks"]
                     if check["code"] == "analysis.ownership")
        self.assertEqual("ok", check["status"])

    def test_other_users_cannot_analyse_the_deck(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()
        with signed_in("bob") as bob:
            self.assertEqual(404, bob.get(f"/api/decks/{deck['id']}/analysis").status_code)
