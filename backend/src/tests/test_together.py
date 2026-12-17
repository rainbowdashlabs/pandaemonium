import tempfile
from pathlib import Path

from db.engine import SessionFactory
from services.card_data import sync_cards
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import DELVER, LLANOWAR, SOL_RING, FakeScryfall


class PlayedTogetherTest(DatabaseTestCase):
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

    def deck(self, client, name: str, cards: list[tuple[str, str]]) -> int:
        deck_id = client.post("/api/decks", json={"name": name, "format": "commander"}).json()["id"]
        for oracle_id, board in cards:
            client.put(f"/api/decks/{deck_id}/cards", json={"oracle_id": oracle_id, "board": board, "delta": 1})
        return deck_id

    def test_cards_from_own_decks_built_alike_are_offered(self):
        target = self.deck(self.alice, "Target", [(LLANOWAR, "main")])
        self.deck(self.alice, "A", [(LLANOWAR, "main"), (SOL_RING, "main")])
        self.deck(self.alice, "B", [(LLANOWAR, "main"), (SOL_RING, "main"), (DELVER, "main")])
        self.deck(self.alice, "C", [(DELVER, "main")])
        self.deck(self.alice, "D", [(LLANOWAR, "main"), (DELVER, "maybe")])
        self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "quantity": 3})
        together = self.alice.get(f"/api/decks/{target}/together").json()
        self.assertEqual([(SOL_RING, 2, 3)], [(entry["card"]["oracle_id"], entry["decks"], entry["owned"]) for entry in together])
        self.assertAlmostEqual(0.5 + 1 / 3, together[0]["score"], places=3)

    def test_cards_outside_the_deck_colours_are_not_offered(self):
        target = self.deck(self.alice, "Elves", [(LLANOWAR, "commander")])
        for name in ("A", "B"):
            self.deck(self.alice, name, [(LLANOWAR, "main"), (DELVER, "main")])
        self.assertEqual([], self.alice.get(f"/api/decks/{target}/together").json())

    def test_other_users_decks_do_not_count_and_stay_private(self):
        target = self.deck(self.alice, "Target", [(LLANOWAR, "main")])
        for name in ("X", "Y"):
            self.deck(self.bob, name, [(LLANOWAR, "main"), (SOL_RING, "main")])
        self.assertEqual([], self.alice.get(f"/api/decks/{target}/together").json())
        self.assertEqual(404, self.bob.get(f"/api/decks/{target}/together").status_code)
