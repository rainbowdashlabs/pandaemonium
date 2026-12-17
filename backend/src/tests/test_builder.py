import hashlib
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sqlalchemy import select

import main
from db.cards import Card, CardTag, CardTextEmbedding
from db.engine import SessionFactory
from recognition.embedding import normalise
from services.card_data import sync_cards
from services.text_index import build_text_index
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import DELVER, LLANOWAR, SOL_RING, FakeScryfall


class FakeTextEmbedder:
    """A deterministic TextEmbedder for tests: each word adds a fixed pseudo-random direction, so texts sharing words are alike."""

    name = "fake-text"

    def __init__(self):
        self.calls = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += len(texts)
        vectors = []
        for text in texts:
            vector = np.zeros(384, np.float32)
            for word in text.lower().split():
                seed = int(hashlib.sha256(word.encode()).hexdigest()[:8], 16)
                vector += np.random.default_rng(seed).standard_normal(384).astype(np.float32)
            vectors.append(normalise(vector))
        return vectors


def green_card(index: int, text: str, value: float = 2.0, rank: int = 100) -> Card:
    return Card(oracle_id=f"00000000-0000-4000-8000-{index:012d}", name=f"Green Card {index}", layout="normal",
                mana_cost="{1}{G}", mana_value=value, type_line="Creature — Elf", oracle_text=text, colors=["G"],
                color_identity=["G"], keywords=[], produced_mana=[], legalities={"commander": "legal", "modern": "legal"},
                edhrec_rank=rank, updated_at=datetime.now(UTC))


FOREST_ID = "00000000-0000-4000-8000-000000009999"


class BuilderTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        self.greens = [green_card(index, f"Create a 1/1 green Elf token. Elf number {index}.", value=index % 7, rank=index + 10)
                       for index in range(1, 16)]
        with SessionFactory.begin() as session:
            session.add_all(self.greens)
            session.add(Card(oracle_id=FOREST_ID, name="Forest", layout="normal", mana_cost="", mana_value=0,
                             type_line="Basic Land — Forest", oracle_text="({T}: Add {G}.)", colors=[],
                             color_identity=["G"], keywords=[], produced_mana=["G"],
                             legalities={"commander": "legal", "modern": "legal"}, edhrec_rank=None,
                             updated_at=datetime.now(UTC)))
            session.flush()
            for card in self.greens[:5]:
                session.add(CardTag(oracle_id=card.oracle_id, tag="ramp"))
            for card in self.greens:
                session.add(CardTag(oracle_id=card.oracle_id, tag="tokens"))
        self.embedder = FakeTextEmbedder()
        build_text_index(SessionFactory, self.embedder)
        main.app.state.text_embedder = self.embedder
        make_user("alice")
        make_user("bob")
        self.alice = signed_in("alice")
        for card in self.greens[:10]:
            self.alice.post("/api/collection", json={"oracle_id": card.oracle_id, "quantity": 1})
        self.alice.post("/api/collection", json={"oracle_id": DELVER, "quantity": 1})

    def tearDown(self):
        self.alice.close()
        super().tearDown()

    def commander_deck(self) -> dict:
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": LLANOWAR, "board": "commander", "quantity": 1})
        self.alice.patch(f"/api/decks/{deck['id']}", json={"mechanics": ["tokens"]})
        return deck

    def test_text_index_embeds_once_and_again_after_a_change(self):
        with SessionFactory() as session:
            self.assertEqual(19, len(session.scalars(select(CardTextEmbedding)).all()))
        self.assertEqual({"embedded": 0}, build_text_index(SessionFactory, self.embedder))
        with SessionFactory.begin() as session:
            session.get(Card, SOL_RING).oracle_text = "{T}: Add {C}{C}{C}."
        self.assertEqual({"embedded": 1}, build_text_index(SessionFactory, self.embedder))

    def test_a_commander_deck_needs_a_commander(self):
        deck = self.alice.post("/api/decks", json={"name": "Empty", "format": "commander"}).json()
        self.assertEqual("builder.commanderMissing",
                         self.alice.post(f"/api/decks/{deck['id']}/build", json={}).json()["detail"])

    def test_the_proposal_takes_free_owned_cards_in_the_identity_and_fills_lands(self):
        deck = self.commander_deck()
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={}).json()
        names = [pick["card"]["name"] for pick in proposal["picks"] if pick["reason"] != "basic"]
        self.assertEqual(10, len(names))
        self.assertNotIn("Delver of Secrets // Insectile Aberration", names)
        reasons = [pick["reason"] for pick in proposal["picks"]]
        self.assertEqual(5, reasons.count("role:ramp"))
        self.assertTrue(all(reason in ("role:ramp", "mechanic", "basic") for reason in reasons))
        forests = [pick for pick in proposal["picks"] if pick["reason"] == "basic"]
        self.assertEqual(["Forest"], [pick["card"]["name"] for pick in forests])
        self.assertEqual(99, sum(pick["quantity"] for pick in proposal["picks"]))
        detail = self.alice.get(f"/api/decks/{deck['id']}").json()
        self.assertEqual(1, len(detail["cards"]))

    def test_a_large_pool_fills_exactly_the_deck_with_lands_for_the_real_curve(self):
        many = [green_card(100 + index, f"Draw a card. Elf {index}.", value=(index % 4) + 1, rank=1000 + index)
                for index in range(120)]
        with SessionFactory.begin() as session:
            session.add_all(many)
        for card in many:
            self.alice.post("/api/collection", json={"oracle_id": card.oracle_id, "quantity": 1})
        expensive = green_card(900, "Create a 9/9 green Elf token.", value=5, rank=5)
        with SessionFactory.begin() as session:
            session.add(expensive)
            session.flush()
            session.add(CardTag(oracle_id=expensive.oracle_id, tag="tokens"))
        self.alice.post("/api/collection", json={"oracle_id": expensive.oracle_id, "quantity": 1})
        deck = self.alice.post("/api/decks", json={"name": "Big", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": expensive.oracle_id, "board": "commander", "quantity": 1})
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={}).json()
        self.assertEqual(99, sum(pick["quantity"] for pick in proposal["picks"]))
        basics = sum(pick["quantity"] for pick in proposal["picks"] if pick["reason"] == "basic")
        self.assertEqual(proposal["lands_target"], basics)
        self.assertLess(proposal["lands_target"], 42)
        self.assertEqual(["tokens"], proposal["mechanics"])

    def test_derived_mechanics_come_from_the_commander(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": self.greens[14].oracle_id, "board": "commander", "quantity": 1})
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={}).json()
        self.assertEqual(["tokens"], proposal["mechanics"])
        self.assertIn("mechanic", {pick["reason"] for pick in proposal["picks"]})

    def test_expensive_spells_are_capped_by_copies(self):
        heavy = [green_card(300 + index, f"Heavy elf {index}.", value=7, rank=1) for index in range(2)]
        with SessionFactory.begin() as session:
            session.add_all(heavy)
        for card in heavy:
            self.alice.post("/api/collection", json={"oracle_id": card.oracle_id, "quantity": 4})
        deck = self.alice.post("/api/decks", json={"name": "Heavy", "format": "modern"}).json()
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={"colors": ["G"]}).json()
        expensive = sum(pick["quantity"] for pick in proposal["picks"] if pick["card"]["mana_value"] >= 6)
        self.assertLessEqual(expensive, 3)

    def test_restricted_cards_get_one_copy_and_deck_cards_more_copies(self):
        with SessionFactory.begin() as session:
            session.get(Card, self.greens[3].oracle_id).legalities = {"vintage": "restricted"}
            session.get(Card, self.greens[4].oracle_id).legalities = {"vintage": "legal"}
        for card in (self.greens[3], self.greens[4]):
            self.alice.post("/api/collection", json={"oracle_id": card.oracle_id, "quantity": 4})
        deck = self.alice.post("/api/decks", json={"name": "Vintage", "format": "vintage"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": self.greens[4].oracle_id, "board": "main", "quantity": 1})
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={"colors": ["G"]}).json()
        quantities = {pick["card"]["oracle_id"]: pick["quantity"] for pick in proposal["picks"]}
        self.assertEqual(1, quantities[self.greens[3].oracle_id])
        self.assertEqual(3, quantities[self.greens[4].oracle_id])

    def test_own_fetch_lands_are_proposed(self):
        wilds = Card(oracle_id="00000000-0000-4000-8000-000000008888", name="Evolving Wilds", layout="normal",
                     mana_cost="", mana_value=0, type_line="Land",
                     oracle_text="{T}, Sacrifice Evolving Wilds: Search your library for a basic land card, put it onto the battlefield tapped.",
                     colors=[], color_identity=[], keywords=[], produced_mana=[], legalities={"commander": "legal"},
                     edhrec_rank=50, updated_at=datetime.now(UTC))
        with SessionFactory.begin() as session:
            session.add(wilds)
        self.alice.post("/api/collection", json={"oracle_id": wilds.oracle_id, "quantity": 1})
        deck = self.commander_deck()
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={}).json()
        self.assertIn(("Evolving Wilds", "land"), [(pick["card"]["name"], pick["reason"]) for pick in proposal["picks"]])

    def test_a_full_deck_still_gets_its_buy_list(self):
        deck = self.commander_deck()
        self.alice.post(f"/api/decks/{deck['id']}/build/apply", json={"lines": [{"oracle_id": FOREST_ID, "quantity": 99}]})
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={"buy_list": True}).json()
        self.assertEqual([], proposal["picks"])
        self.assertTrue(proposal["buy"])

    def test_every_card_appears_once_in_a_proposal(self):
        for card in self.greens[:10]:
            self.alice.post("/api/collection", json={"oracle_id": card.oracle_id, "quantity": 4})
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={"colors": ["G"]}).json()
        ids = [pick["card"]["oracle_id"] for pick in proposal["picks"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(60, sum(pick["quantity"] for pick in proposal["picks"]))

    def test_basic_lands_split_counts_the_lands_already_in_the_deck(self):
        """Green symbols: commander and ten owned green cards (11); blue: commander, a blue card and Delver (3)."""
        island = Card(oracle_id="00000000-0000-4000-8000-000000007777", name="Island", layout="normal", mana_cost="",
                      mana_value=0, type_line="Basic Land — Island", oracle_text="({T}: Add {U}.)", colors=[],
                      color_identity=["U"], keywords=[], produced_mana=["U"], legalities={"commander": "legal"},
                      updated_at=datetime.now(UTC))
        blue = green_card(500, "Draw a card.", value=2)
        blue.mana_cost, blue.color_identity, blue.colors = "{1}{U}", ["U"], ["U"]
        commander = green_card(501, "Create a token.", value=3)
        commander.mana_cost, commander.color_identity = "{1}{G}{U}", ["G", "U"]
        commander.type_line = "Legendary Creature — Elf"
        with SessionFactory.begin() as session:
            session.add_all([island, blue, commander])
        deck = self.alice.post("/api/decks", json={"name": "Simic", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": commander.oracle_id, "board": "commander", "quantity": 1})
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": island.oracle_id, "board": "main", "quantity": 10})
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": blue.oracle_id, "board": "main", "quantity": 1})
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={}).json()
        basics = {pick["card"]["name"]: pick["quantity"] for pick in proposal["picks"] if pick["reason"] == "basic"}
        lands = 10 + sum(basics.values())
        blue_share = 3 / 14
        self.assertLessEqual(abs(10 + basics.get("Island", 0) - lands * blue_share), 1.5)

    def test_excluded_and_planned_cards_stay_out(self):
        deck = self.commander_deck()
        other = self.alice.post("/api/decks", json={"name": "Other", "format": "commander"}).json()
        self.alice.put(f"/api/decks/{other['id']}/cards", json={"oracle_id": self.greens[0].oracle_id, "board": "main", "quantity": 1})
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build",
                                   json={"exclude": [self.greens[1].oracle_id]}).json()
        ids = {pick["card"]["oracle_id"] for pick in proposal["picks"]}
        self.assertNotIn(self.greens[0].oracle_id, ids)
        self.assertNotIn(self.greens[1].oracle_id, ids)

    def test_the_buy_list_holds_cards_without_free_copies(self):
        deck = self.commander_deck()
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={"buy_list": True}).json()
        bought = {pick["card"]["oracle_id"] for pick in proposal["buy"]}
        owned = {card.oracle_id for card in self.greens[:10]}
        self.assertTrue(bought)
        self.assertFalse(bought & owned)
        self.assertTrue(bought <= {card.oracle_id for card in self.greens[10:]} | {SOL_RING})

    def test_a_constructed_deck_takes_colours_and_up_to_four_free_copies(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()
        self.assertEqual("builder.colors", self.alice.post(f"/api/decks/{deck['id']}/build", json={}).json()["detail"])
        self.alice.post("/api/collection", json={"oracle_id": self.greens[0].oracle_id, "quantity": 6})
        proposal = self.alice.post(f"/api/decks/{deck['id']}/build", json={"colors": ["G"]}).json()
        quantities = {pick["card"]["oracle_id"]: pick["quantity"] for pick in proposal["picks"]}
        self.assertEqual(4, quantities[self.greens[0].oracle_id])
        self.assertEqual(1, quantities[self.greens[2].oracle_id])
        self.assertEqual(422, self.alice.post(f"/api/decks/{deck['id']}/build", json={"colors": ["X"]}).status_code)

    def test_applying_adds_the_chosen_cards_to_the_main_deck(self):
        deck = self.commander_deck()
        detail = self.alice.post(f"/api/decks/{deck['id']}/build/apply", json={"lines": [
            {"oracle_id": self.greens[0].oracle_id, "quantity": 1}, {"oracle_id": FOREST_ID, "quantity": 30}]}).json()
        self.assertEqual([("commander", 1), ("main", 30), ("main", 1)],
                         [(line["board"], line["quantity"]) for line in detail["cards"]])
        self.assertEqual(404, self.alice.post(f"/api/decks/{deck['id']}/build/apply",
                                              json={"lines": [{"oracle_id": "nope", "quantity": 1}]}).status_code)
        with signed_in("bob") as bob:
            self.assertEqual(404, bob.post(f"/api/decks/{deck['id']}/build", json={}).status_code)
            self.assertEqual(404, bob.post(f"/api/decks/{deck['id']}/build/apply", json={"lines": []}).status_code)
