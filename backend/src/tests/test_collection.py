import tempfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from db.cards import Card, Printing
from db.collection import CollectionEntry
from db.engine import SessionFactory
from services.card_data import sync_cards
from services.card_import import import_cards, import_printings
from tests.auth_client import app_client as signed_out, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import DELVER, GERMAN_ELVES, LLANOWAR, SOL_RING, FakeScryfall, oracle_entries, printing_entries


FOREST = "b34bb2dc-c1af-4d77-b0b3-a0fb342a5fc6"


class CollectionTest(DatabaseTestCase):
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

    def location(self, client, name: str) -> int:
        response = client.post("/api/locations", json={"name": name})
        self.assertEqual(201, response.status_code, response.text)
        return response.json()["id"]

    def add(self, client, oracle_id: str, **fields) -> dict:
        response = client.post("/api/collection", json={"oracle_id": oracle_id, **fields})
        self.assertEqual(201, response.status_code, response.text)
        return response.json()

    def test_adding_the_same_card_slot_raises_the_quantity(self):
        box = self.location(self.alice, "Box 1")
        first = self.add(self.alice, SOL_RING, quantity=2, location_id=box)
        second = self.add(self.alice, SOL_RING, quantity=3, location_id=box)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(5, second["quantity"])
        self.assertEqual("Box 1", second["location"])
        other = self.add(self.alice, SOL_RING, quantity=1)
        self.assertNotEqual(first["id"], other["id"])
        foil = self.add(self.alice, SOL_RING, quantity=1, foil=True)
        self.assertNotEqual(other["id"], foil["id"])
        page = self.alice.get("/api/collection").json()
        self.assertEqual((3, 7), (page["total_entries"], page["total_cards"]))

    def test_taking_one_copy_lowers_the_entry_as_it_is_now_and_removes_its_last(self):
        entry = self.add(self.alice, SOL_RING, quantity=2)
        self.assertEqual(404, self.bob.post(f"/api/collection/{entry['id']}/take-one").status_code)
        self.assertEqual(1, self.alice.post(f"/api/collection/{entry['id']}/take-one").json()["quantity"])
        self.assertIsNone(self.alice.post(f"/api/collection/{entry['id']}/take-one").json())
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])

    def test_collections_and_locations_are_private(self):
        box = self.location(self.alice, "Box 1")
        entry = self.add(self.alice, SOL_RING, location_id=box)
        self.assertEqual(0, self.bob.get("/api/collection").json()["total_entries"])
        self.assertEqual([], self.bob.get("/api/locations").json())
        self.assertEqual(404, self.bob.patch(f"/api/collection/{entry['id']}", json={"quantity": 9}).status_code)
        self.assertEqual(404, self.bob.delete(f"/api/collection/{entry['id']}").status_code)
        self.assertEqual(404, self.bob.post("/api/collection", json={"oracle_id": SOL_RING, "location_id": box}).status_code)
        self.assertEqual(404, self.bob.patch(f"/api/locations/{box}", json={"name": "Mine"}).status_code)
        self.assertEqual(404, self.bob.delete(f"/api/locations/{box}").status_code)
        self.assertEqual(1, self.alice.get("/api/collection").json()["total_cards"])
        self.assertEqual(201, self.bob.post("/api/locations", json={"name": "Box 1"}).status_code)

    def test_foreign_locations_can_be_neither_moved_to_nor_listed(self):
        theirs = self.location(self.bob, "Bob's Box")
        self.add(self.bob, SOL_RING, quantity=3, location_id=theirs)
        mine = self.add(self.alice, SOL_RING)
        self.assertEqual(404, self.alice.patch(f"/api/collection/{mine['id']}", json={"location_id": theirs}).status_code)
        self.assertIsNone(self.alice.get("/api/collection").json()["entries"][0]["location_id"])
        self.assertEqual(0, self.alice.get("/api/collection", params={"location": str(theirs)}).json()["total_entries"])
        self.location(self.alice, "Alice's Box")
        self.assertEqual([0], [location["cards"] for location in self.alice.get("/api/locations").json()])
        self.assertEqual([3], [location["cards"] for location in self.bob.get("/api/locations").json()])

    def test_location_names_are_unique_per_user_and_trimmed(self):
        self.location(self.alice, "  Binder  ")
        self.assertEqual("location.nameTaken", self.alice.post("/api/locations", json={"name": "Binder"}).json()["detail"])
        self.assertEqual(422, self.alice.post("/api/locations", json={"name": "   "}).status_code)
        names = [location["name"] for location in self.alice.get("/api/locations").json()]
        self.assertEqual(["Binder"], names)

    def test_quantity_zero_removes_and_moving_merges(self):
        box = self.location(self.alice, "Box")
        binder = self.location(self.alice, "Binder")
        in_box = self.add(self.alice, LLANOWAR, quantity=2, location_id=box)
        in_binder = self.add(self.alice, LLANOWAR, quantity=1, location_id=binder)
        moved = self.alice.patch(f"/api/collection/{in_box['id']}", json={"location_id": binder}).json()
        self.assertEqual((in_binder["id"], 3), (moved["id"], moved["quantity"]))
        unplaced = self.alice.patch(f"/api/collection/{moved['id']}", json={"location_id": None}).json()
        self.assertIsNone(unplaced["location_id"])
        kept = self.alice.patch(f"/api/collection/{moved['id']}", json={"quantity": 1}).json()
        self.assertIsNone(kept["location_id"])
        self.assertEqual(200, self.alice.patch(f"/api/collection/{moved['id']}", json={"quantity": 0}).status_code)
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])

    def test_one_copy_turns_foil_and_back(self):
        box = self.location(self.alice, "Box")
        plain = self.add(self.alice, SOL_RING, quantity=3, location_id=box)
        foil = self.alice.post(f"/api/collection/{plain['id']}/finish", json={"foil": True})
        self.assertEqual(200, foil.status_code, foil.text)
        self.assertEqual((True, 1, box), (foil.json()["foil"], foil.json()["quantity"], foil.json()["location_id"]))
        again = self.alice.post(f"/api/collection/{plain['id']}/finish", json={"foil": True}).json()
        self.assertEqual((foil.json()["id"], 2), (again["id"], again["quantity"]))
        back = self.alice.post(f"/api/collection/{again['id']}/finish", json={"foil": False}).json()
        self.assertEqual((plain["id"], 2), (back["id"], back["quantity"]))
        same = self.alice.post(f"/api/collection/{plain['id']}/finish", json={"foil": False}).json()
        self.assertEqual((plain["id"], 2), (same["id"], same["quantity"]))
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual({(False, 2), (True, 1)}, {(entry["foil"], entry["quantity"]) for entry in entries})
        self.assertEqual(404, self.bob.post(f"/api/collection/{plain['id']}/finish", json={"foil": True}).status_code)

    def test_the_last_copy_turning_foil_leaves_no_empty_entry(self):
        plain = self.add(self.alice, SOL_RING)
        foil = self.alice.post(f"/api/collection/{plain['id']}/finish", json={"foil": True}).json()
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(foil["id"], True, 1)], [(entry["id"], entry["foil"], entry["quantity"]) for entry in entries])

    def test_deleting_a_location_keeps_its_cards_without_location(self):
        box = self.location(self.alice, "Box")
        self.add(self.alice, SOL_RING, quantity=2, location_id=box)
        self.add(self.alice, SOL_RING, quantity=1)
        self.assertEqual(204, self.alice.delete(f"/api/locations/{box}").status_code)
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(None, 3)], [(entry["location_id"], entry["quantity"]) for entry in entries])

    def test_filters(self):
        box = self.location(self.alice, "Box")
        self.add(self.alice, SOL_RING, location_id=box)
        self.add(self.alice, LLANOWAR)
        self.add(self.alice, DELVER)

        def names(**params):
            return [entry["card"]["name"] for entry in self.alice.get("/api/collection", params=params).json()["entries"]]

        self.assertEqual(["Sol Ring"], names(location=str(box)))
        self.assertEqual(["Delver of Secrets // Insectile Aberration", "Llanowar Elves"], names(location="none"))
        self.assertEqual(["Llanowar Elves", "Sol Ring"], names(identity="G"))
        self.assertEqual(["Llanowar Elves"], names(q="llan"))
        self.assertEqual(422, self.alice.get("/api/collection", params={"location": "abc"}).status_code)

    def test_unknown_cards_and_foreign_printings_are_refused(self):
        self.assertEqual(404, self.alice.post("/api/collection", json={"oracle_id": "nope"}).status_code)
        for printing_id in ("11111111-1111-1111-1111-111111111111", "garbage"):
            wrong = self.alice.post("/api/collection", json={"oracle_id": LLANOWAR, "printing_id": printing_id})
            self.assertEqual("collection.printing", wrong.json()["detail"], printing_id)

    def test_quantities_stay_within_the_cap(self):
        entry = self.add(self.alice, SOL_RING, quantity=9999)
        self.assertEqual(9999, self.add(self.alice, SOL_RING, quantity=5)["quantity"])
        self.assertEqual(422, self.alice.patch(f"/api/collection/{entry['id']}", json={"quantity": 10_000}).status_code)

    def test_import_previews_and_then_applies(self):
        box = self.location(self.alice, "Box")
        content = "2 Sol Ring\n1 Sol Ring (LEA) 270\nLlanowar Elves\nBlack Lotus\n"
        preview = self.alice.post("/api/collection/import", json={"content": content, "location_id": box}).json()
        self.assertFalse(preview["applied"])
        self.assertEqual(4, preview["cards"])
        self.assertEqual(["Black Lotus"], preview["unmatched"])
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])
        applied = self.alice.post("/api/collection/import",
                                  json={"content": content, "location_id": box, "apply": True}).json()
        self.assertTrue(applied["applied"])
        page = self.alice.get("/api/collection").json()
        self.assertEqual((3, 4), (page["total_entries"], page["total_cards"]))
        self.assertEqual({"Box"}, {entry["location"] for entry in page["entries"]})
        self.assertEqual(404, self.bob.post("/api/collection/import",
                                            json={"content": content, "location_id": box}).status_code)

    def test_a_printing_import_keeps_printings_and_cards_someone_owns(self):
        self.add(self.alice, SOL_RING, printing_id="22222222-2222-2222-2222-222222222222")
        self.add(self.alice, SOL_RING)
        self.add(self.alice, DELVER, printing_id="77777777-7777-7777-7777-777777777777")
        kept = [entry for entry in printing_entries() if entry["id"][0] not in "27"]
        with SessionFactory.begin() as session:
            import_printings(session, kept, min_share=0)
        with SessionFactory() as session:
            self.assertIsNotNone(session.get(Printing, "22222222-2222-2222-2222-222222222222"))
            self.assertIsNotNone(session.get(Card, DELVER))
            self.assertEqual(3, len(session.scalars(select(CollectionEntry)).all()))

    def test_a_card_import_keeps_cards_someone_owns(self):
        self.add(self.alice, SOL_RING)
        with SessionFactory.begin() as session:
            import_cards(session, [entry for entry in oracle_entries() if entry.get("oracle_id") not in (SOL_RING, DELVER)],
                         min_share=0)
        with SessionFactory() as session:
            self.assertIsNotNone(session.get(Card, SOL_RING))
            self.assertIsNone(session.get(Card, DELVER))
            self.assertEqual(1, len(session.scalars(select(CollectionEntry)).all()))

    def test_printings_of_a_card_merge_into_one_entry_per_finish(self):
        box = self.location(self.alice, "Box")
        self.add(self.alice, SOL_RING, location_id=box, printing_id="11111111-1111-1111-1111-111111111111", quantity=2)
        self.add(self.alice, SOL_RING, location_id=box, printing_id="22222222-2222-2222-2222-222222222222")
        self.add(self.alice, SOL_RING, location_id=box, quantity=3)
        self.add(self.alice, SOL_RING, location_id=box, printing_id="22222222-2222-2222-2222-222222222222", foil=True)
        self.add(self.alice, SOL_RING, quantity=4, printing_id="11111111-1111-1111-1111-111111111111")
        response = self.alice.post("/api/collection/merge-printings", json={"oracle_id": SOL_RING, "location_id": box})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual([(6, False, None), (1, True, None)],
                         [(entry["quantity"], entry["foil"], entry["printing_id"]) for entry in response.json()])
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual(sorted([(6, False, box, None), (1, True, box, None), (4, False, None, "11111111-1111-1111-1111-111111111111")],
                                key=str),
                         sorted([(entry["quantity"], entry["foil"], entry["location_id"], entry["printing_id"]) for entry in entries],
                                key=str))

    def test_merging_needs_an_own_location_and_keeps_basic_land_printings(self):
        theirs = self.location(self.bob, "Bob's")
        response = self.alice.post("/api/collection/merge-printings", json={"oracle_id": SOL_RING, "location_id": theirs})
        self.assertEqual(404, response.status_code, response.text)
        with SessionFactory.begin() as session:
            session.add(Card(oracle_id=FOREST, name="Forest", layout="normal", mana_cost="", mana_value=0,
                             type_line="Basic Land — Forest", oracle_text="({T}: Add {G}.)", colors=[],
                             color_identity=["G"], keywords=[], produced_mana=["G"], legalities={},
                             edhrec_rank=None, updated_at=datetime.now(UTC)))
        response = self.alice.post("/api/collection/merge-printings", json={"oracle_id": FOREST})
        self.assertEqual((400, "collection.basicLand"), (response.status_code, response.json()["detail"]))
        self.assertEqual(401, signed_out().post("/api/collection/merge-printings", json={"oracle_id": SOL_RING}).status_code)
        for oracle_id, status in (("00000000-0000-0000-0000-000000000000", 404), ("garbage", 404)):
            response = self.alice.post("/api/collection/merge-printings", json={"oracle_id": oracle_id})
            self.assertEqual(status, response.status_code, (oracle_id, response.text))

    def test_entries_of_a_german_printing_carry_its_printed_name(self):
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        entry = self.add(self.alice, LLANOWAR, printing_id=GERMAN_ELVES)
        self.assertEqual(("de", "Elfen von Llanowar", "Llanowar Elves"), (entry["lang"], entry["printed_name"], entry["card"]["name"]))

    def test_entries_and_the_collection_carry_their_value(self):
        self.add(self.alice, SOL_RING, printing_id="11111111-1111-1111-1111-111111111111", quantity=2)
        self.add(self.alice, SOL_RING, printing_id="11111111-1111-1111-1111-111111111111", foil=True)
        self.add(self.alice, SOL_RING)
        self.add(self.alice, DELVER)
        page = self.alice.get("/api/collection").json()
        prices = sorted(((entry["quantity"], entry["foil"], entry["printing_id"] is not None, entry["price_eur"])
                         for entry in page["entries"]), key=str)
        self.assertEqual(sorted([(2, False, True, 1.5), (1, True, True, 3.0), (1, False, False, 1.5), (1, False, False, None)],
                                key=str), prices)
        self.assertEqual(7.5, page["total_value_eur"])
        self.add(self.alice, SOL_RING, printing_id="22222222-2222-2222-2222-222222222222", foil=True)
        foil_without_price = next(entry for entry in self.alice.get("/api/collection").json()["entries"]
                                  if entry["foil"] and entry["printing_id"] == "22222222-2222-2222-2222-222222222222")
        self.assertEqual(1.5, foil_without_price["price_eur"])
        ring = next(entry for entry in page["entries"] if entry["card"]["name"] == "Sol Ring")
        self.assertEqual(1.5, ring["card"]["price_eur"])
