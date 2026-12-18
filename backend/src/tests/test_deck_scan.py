import tempfile
from pathlib import Path

from sqlalchemy import select

from db.collection import CollectionEntry, Location
from db.decks import Deck, DeckCard
from db.engine import SessionFactory
from db.users import AppUser
from services.card_data import sync_cards
from services.collection import CollectionRejected, add_cards
from services.deck_scan import Source, deck_location, scan_into_deck, undo_deck_scan
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import SOL_RING, TOKEN, FakeScryfall

C21 = "11111111-1111-1111-1111-111111111111"
LEA = "22222222-2222-2222-2222-222222222222"


class DeckScanTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        make_user("alice")
        make_user("bob")
        self.user_id = self.session.scalar(select(AppUser.id).where(AppUser.username == "alice"))
        self.deck = Deck(user_id=self.user_id, name="Elves", format="commander", description="", mechanics=[])
        self.session.add(self.deck)
        self.session.flush()

    def entries(self) -> set[tuple]:
        return {(entry.location_id, entry.printing_id, entry.foil, entry.quantity)
                for entry in self.session.scalars(select(CollectionEntry))}

    def main_board(self) -> int:
        return self.session.scalar(select(DeckCard.quantity).where(DeckCard.deck_id == self.deck.id)) or 0

    def test_the_deck_location_is_made_once_and_avoids_taken_names(self):
        self.session.add(Location(user_id=self.user_id, name="Elves"))
        self.session.flush()
        location = deck_location(self.session, self.deck)
        self.assertEqual("Elves (Deck)", location.name)
        self.assertEqual(location.id, deck_location(self.session, self.deck).id)
        self.assertEqual(location.id, self.deck.location_id)

    def test_a_copy_is_taken_from_the_stock_with_its_printing(self):
        box = Location(user_id=self.user_id, name="Box")
        self.session.add(box)
        self.session.flush()
        add_cards(self.session, self.user_id, SOL_RING, 2, box.id, LEA, foil=True)
        add_cards(self.session, self.user_id, SOL_RING, 3, None, None)
        plain = scan_into_deck(self.session, self.user_id, self.deck, SOL_RING, LEA, from_stock=True)
        self.assertEqual(Source(None, None, False), plain.source)
        undo_deck_scan(self.session, self.user_id, self.deck.id, plain.entry.id, plain.source)
        scanned = scan_into_deck(self.session, self.user_id, self.deck, SOL_RING, LEA, from_stock=True, foil=True)
        self.assertEqual(Source(box.id, LEA, True), scanned.source)
        deck_place = self.deck.location_id
        self.assertEqual({(box.id, LEA, True, 1), (None, None, False, 3), (deck_place, LEA, True, 1)}, self.entries())
        self.assertEqual(1, self.main_board())
        undo_deck_scan(self.session, self.user_id, self.deck.id, scanned.entry.id, scanned.source)
        self.assertEqual({(box.id, LEA, True, 2), (None, None, False, 3)}, self.entries())
        self.assertEqual(0, self.main_board())

    def test_without_stock_or_when_adding_the_copy_is_new(self):
        scanned = scan_into_deck(self.session, self.user_id, self.deck, SOL_RING, None, from_stock=True)
        self.assertIsNone(scanned.source)
        box = Location(user_id=self.user_id, name="Box")
        self.session.add(box)
        self.session.flush()
        add_cards(self.session, self.user_id, SOL_RING, 1, box.id, None)
        again = scan_into_deck(self.session, self.user_id, self.deck, SOL_RING, C21, from_stock=False)
        self.assertIsNone(again.source)
        deck_place = self.deck.location_id
        self.assertEqual({(deck_place, None, False, 1), (deck_place, C21, False, 1), (box.id, None, False, 1)},
                         self.entries())
        self.assertEqual(2, self.main_board())
        undo_deck_scan(self.session, self.user_id, self.deck.id, again.entry.id, None)
        self.assertEqual({(deck_place, None, False, 1), (box.id, None, False, 1)}, self.entries())

    def test_undo_checks_the_printing_and_forgives_a_deleted_location(self):
        box = Location(user_id=self.user_id, name="Box")
        self.session.add(box)
        self.session.flush()
        add_cards(self.session, self.user_id, SOL_RING, 1, box.id, None)
        scanned = scan_into_deck(self.session, self.user_id, self.deck, SOL_RING, None, from_stock=True)
        for printing_id in ("66666666-6666-6666-6666-666666666666", "00000000-0000-0000-0000-000000000000"):
            with self.assertRaises(CollectionRejected) as raised:
                undo_deck_scan(self.session, self.user_id, self.deck.id, scanned.entry.id,
                               Source(box.id, printing_id, False))
            self.assertEqual("collection.printing", str(raised.exception))
        self.session.delete(box)
        self.session.flush()
        undo_deck_scan(self.session, self.user_id, self.deck.id, scanned.entry.id, Source(box.id, LEA, False))
        self.assertEqual({(None, LEA, False, 1)}, self.entries())

    def test_a_token_lies_with_the_deck_but_stays_off_its_boards(self):
        scanned = scan_into_deck(self.session, self.user_id, self.deck, TOKEN, None, from_stock=True)
        self.assertEqual(0, self.main_board())
        self.assertEqual({(self.deck.location_id, None, False, 1)}, self.entries())
        undo_deck_scan(self.session, self.user_id, self.deck.id, scanned.entry.id, scanned.source)
        self.assertEqual(set(), self.entries())

    def test_copies_in_another_deck_are_not_taken(self):
        other = Deck(user_id=self.user_id, name="Goblins", format="commander", description="", mechanics=[])
        self.session.add(other)
        self.session.flush()
        scan_into_deck(self.session, self.user_id, other, SOL_RING, None, from_stock=False)
        scanned = scan_into_deck(self.session, self.user_id, self.deck, SOL_RING, None, from_stock=True)
        self.assertIsNone(scanned.source)


class DeckScanUndoRouteTest(DatabaseTestCase):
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

    def test_undo_needs_the_users_deck_entry_and_source(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()["id"]
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "location_id": box})
        with SessionFactory.begin() as session:
            scanned = scan_into_deck(session, session.get(Deck, deck).user_id, session.get(Deck, deck), SOL_RING,
                                     None, from_stock=True)
            entry_id = scanned.entry.id
        theirs = self.bob.post("/api/locations", json={"name": "Bob's"}).json()["id"]
        foreign = self.alice.post(f"/api/decks/{deck}/scan-undo",
                                  json={"entry_id": entry_id, "source": {"location_id": theirs}})
        self.assertEqual(404, foreign.status_code, foreign.text)
        self.assertEqual(404, self.bob.post(f"/api/decks/{deck}/scan-undo", json={"entry_id": entry_id}).status_code)
        done = self.alice.post(f"/api/decks/{deck}/scan-undo", json={"entry_id": entry_id, "source": {"location_id": box}})
        self.assertEqual(204, done.status_code, done.text)
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(box, 1)], [(entry["location_id"], entry["quantity"]) for entry in entries])

    def test_a_review_pick_goes_into_the_deck_like_a_scan(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()["id"]
        response = self.alice.post(f"/api/decks/{deck}/scan", json={"oracle_id": SOL_RING, "printing_id": LEA})
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual(("lea", None), (response.json()["set_code"], response.json()["source"]))
        wrong = self.alice.post(f"/api/decks/{deck}/scan", json={"oracle_id": SOL_RING, "printing_id": "66666666-6666-6666-6666-666666666666"})
        self.assertEqual(400, wrong.status_code)
        self.assertEqual(404, self.bob.post(f"/api/decks/{deck}/scan", json={"oracle_id": SOL_RING}).status_code)
        self.assertEqual(404, self.alice.post(f"/api/decks/{deck}/scan", json={"oracle_id": "garbage"}).status_code)
