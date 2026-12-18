import tempfile
from pathlib import Path

from sqlalchemy import select

from db.cards import Card
from db.engine import SessionFactory
from services.card_data import sync_cards
from services.card_import import import_cards
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import DELVER, LLANOWAR, SOL_RING, FakeScryfall, oracle_entries


class DecksTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        make_user("alice")
        make_user("bob")
        self.alice = signed_in("alice")
        self.bob = signed_in("bob")

    def tearDown(self):
        self.alice.close()
        self.bob.close()
        super().tearDown()

    def deck(self, client=None, name="Elves", format_name="modern") -> dict:
        response = (client or self.alice).post("/api/decks", json={"name": name, "format": format_name})
        self.assertEqual(201, response.status_code, response.text)
        return response.json()

    def put(self, deck_id, oracle_id, board="main", quantity=1, client=None):
        return (client or self.alice).put(f"/api/decks/{deck_id}/cards",
                                          json={"oracle_id": oracle_id, "board": board, "quantity": quantity})

    def test_create_change_list_and_delete(self):
        deck = self.deck()
        self.assertEqual(["deck.size.minimum"], [issue["code"] for issue in deck["issues"]])
        self.assertEqual({"standard", "pioneer", "legacy", "vintage", "pauper"},
                         {fit["format"] for fit in deck["other_formats"]})
        changed = self.alice.patch(f"/api/decks/{deck['id']}", json={"name": "Green", "format": "commander",
                                                                     "mechanics": ["tokens", "tokens"]}).json()
        self.assertEqual(("Green", "commander", ["tokens"]), (changed["name"], changed["format"], changed["mechanics"]))
        for mechanics in (["nope"], ["ramp"]):
            self.assertEqual("deck.mechanic",
                             self.alice.patch(f"/api/decks/{deck['id']}", json={"mechanics": mechanics}).json()["detail"])
        self.assertEqual(422, self.alice.patch(f"/api/decks/{deck['id']}",
                                               json={"mechanics": ["tokens", "counters", "graveyard"]}).status_code)
        self.assertEqual("deck.format", self.alice.patch(f"/api/decks/{deck['id']}", json={"format": "nope"}).json()["detail"])
        self.assertEqual(["Green"], [summary["name"] for summary in self.alice.get("/api/decks").json()])
        self.assertEqual(204, self.alice.delete(f"/api/decks/{deck['id']}").status_code)
        self.assertEqual([], self.alice.get("/api/decks").json())

    def test_decks_are_private(self):
        deck = self.deck()
        self.assertEqual([], self.bob.get("/api/decks").json())
        for response in (self.bob.get(f"/api/decks/{deck['id']}"), self.put(deck["id"], SOL_RING, client=self.bob),
                         self.bob.patch(f"/api/decks/{deck['id']}", json={"name": "Mine"}),
                         self.bob.delete(f"/api/decks/{deck['id']}"),
                         self.bob.get(f"/api/decks/{deck['id']}/export"),
                         self.bob.post(f"/api/decks/{deck['id']}/import", json={"content": "1 Sol Ring"})):
            self.assertEqual(404, response.status_code)

    def test_setting_cards_and_boards(self):
        deck = self.deck()
        self.put(deck["id"], SOL_RING, quantity=2)
        self.put(deck["id"], SOL_RING, board="side", quantity=1)
        detail = self.put(deck["id"], SOL_RING, quantity=3).json()
        self.assertEqual([("main", 3), ("side", 1)], [(line["board"], line["quantity"]) for line in detail["cards"]])
        detail = self.put(deck["id"], SOL_RING, board="side", quantity=0).json()
        self.assertEqual([("main", 3)], [(line["board"], line["quantity"]) for line in detail["cards"]])
        self.assertEqual("deck.board", self.put(deck["id"], SOL_RING, board="hand").json()["detail"])
        self.assertEqual(404, self.put(deck["id"], "nope").status_code)

    def test_deck_cards_carry_their_printed_names_for_the_search(self):
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        deck = self.deck()
        self.put(deck["id"], LLANOWAR)
        detail = self.put(deck["id"], SOL_RING).json()
        names = {line["card"]["name"]: line["printed_names"] for line in detail["cards"]}
        self.assertIn("Elfen von Llanowar", names["Llanowar Elves"])
        self.assertEqual([], names["Sol Ring"])

    def test_deltas_add_up_and_remove_at_zero(self):
        deck = self.deck()
        for _ in range(3):
            self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": SOL_RING, "board": "main", "delta": 1})
        detail = self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": SOL_RING, "board": "main", "delta": -1}).json()
        self.assertEqual([2], [line["quantity"] for line in detail["cards"]])
        detail = self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": SOL_RING, "board": "main", "delta": -5}).json()
        self.assertEqual([], detail["cards"])
        self.alice.put(f"/api/decks/{deck['id']}/cards", json={"oracle_id": SOL_RING, "board": "main", "delta": 2})
        for expected in ([1], []):
            detail = self.alice.put(f"/api/decks/{deck['id']}/cards",
                                    json={"oracle_id": SOL_RING, "board": "main", "delta": -1}).json()
            self.assertEqual(expected, [line["quantity"] for line in detail["cards"]])
        both = self.alice.put(f"/api/decks/{deck['id']}/cards",
                              json={"oracle_id": SOL_RING, "board": "main", "delta": 1, "quantity": 1})
        self.assertEqual("deck.quantity", both.json()["detail"])

    def test_moving_a_card_merges_into_the_target_board(self):
        deck = self.deck()
        self.put(deck["id"], SOL_RING, quantity=2)
        self.put(deck["id"], SOL_RING, board="side", quantity=1)
        detail = self.alice.post(f"/api/decks/{deck['id']}/cards/move",
                                 json={"oracle_id": SOL_RING, "source": "side", "target": "main"}).json()
        self.assertEqual([("main", 3)], [(line["board"], line["quantity"]) for line in detail["cards"]])
        refused = self.alice.post(f"/api/decks/{deck['id']}/cards/move",
                                  json={"oracle_id": SOL_RING, "source": "main", "target": "hand"})
        self.assertEqual("deck.board", refused.json()["detail"])

    def test_ownership_counts_collection_and_other_decks(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "quantity": 1, "location_id": box})
        self.alice.post("/api/collection", json={"oracle_id": LLANOWAR, "quantity": 1})
        first = self.deck(name="First")
        second = self.deck(name="Second")
        self.put(first["id"], SOL_RING)
        self.put(first["id"], LLANOWAR, quantity=2)
        self.put(first["id"], DELVER, board="maybe")
        detail = self.put(second["id"], SOL_RING).json()
        self.assertEqual("shared", detail["cards"][0]["ownership"]["status"])
        self.assertEqual([["First", 1]], detail["cards"][0]["ownership"]["other_decks"])
        self.assertEqual([["Box", 1]], detail["cards"][0]["ownership"]["locations"])
        statuses = {line["card"]["oracle_id"]: line["ownership"]["status"]
                    for line in self.alice.get(f"/api/decks/{first['id']}").json()["cards"]}
        self.assertEqual({SOL_RING: "shared", LLANOWAR: "partial", DELVER: "missing"}, statuses)
        self.alice.delete(f"/api/decks/{second['id']}")
        statuses = {line["card"]["oracle_id"]: line["ownership"]["status"]
                    for line in self.alice.get(f"/api/decks/{first['id']}").json()["cards"]}
        self.assertEqual("owned", statuses[SOL_RING])
        self.bob.post("/api/collection", json={"oracle_id": DELVER, "quantity": 4})
        self.assertEqual("missing", statuses[DELVER])

    def test_import_with_sections_and_export(self):
        deck = self.deck(format_name="commander")
        content = "Commander\n1 Delver of Secrets\n\nDeck\n1 Sol Ring\n1 Llanowar Elves\n\nSideboard:\n1 Llanowar Elves\nMaybeboard\n1 Black Lotus\n"
        preview = self.alice.post(f"/api/decks/{deck['id']}/import", json={"content": content}).json()
        self.assertEqual((False, 4, ["Black Lotus"]), (preview["applied"], preview["cards"], preview["unmatched"]))
        self.assertEqual([], self.alice.get(f"/api/decks/{deck['id']}").json()["cards"])
        self.alice.post(f"/api/decks/{deck['id']}/import", json={"content": content, "apply": True})
        self.alice.post(f"/api/decks/{deck['id']}/import", json={"content": "1 Sol Ring", "apply": True})
        detail = self.alice.get(f"/api/decks/{deck['id']}").json()
        self.assertEqual([("commander", "Delver of Secrets // Insectile Aberration", 1), ("main", "Llanowar Elves", 1),
                          ("main", "Sol Ring", 2), ("side", "Llanowar Elves", 1)],
                         [(line["board"], line["card"]["name"], line["quantity"]) for line in detail["cards"]])
        export = self.alice.get(f"/api/decks/{deck['id']}/export").text
        self.assertEqual("Commander\n1 Delver of Secrets\n\nDeck\n1 Llanowar Elves\n2 Sol Ring\n\nSideboard\n1 Llanowar Elves\n",
                         export)
        self.alice.post(f"/api/decks/{deck['id']}/import", json={"content": "1 Sol Ring", "apply": True, "replace": True})
        self.assertEqual(1, len(self.alice.get(f"/api/decks/{deck['id']}").json()["cards"]))

    def test_deck_list_shows_size_and_commanders(self):
        deck = self.deck(format_name="commander")
        self.put(deck["id"], DELVER, board="commander")
        self.put(deck["id"], SOL_RING, quantity=1)
        self.put(deck["id"], LLANOWAR, board="side")
        summary = self.alice.get("/api/decks").json()[0]
        self.assertEqual(2, summary["cards"])
        self.assertEqual([DELVER], [card["oracle_id"] for card in summary["commanders"]])

    def test_a_card_import_keeps_cards_in_decks(self):
        deck = self.deck()
        self.put(deck["id"], SOL_RING)
        with SessionFactory.begin() as session:
            import_cards(session, [entry for entry in oracle_entries() if entry.get("oracle_id") != SOL_RING], min_share=0)
        with SessionFactory() as session:
            self.assertIsNotNone(session.get(Card, SOL_RING))
