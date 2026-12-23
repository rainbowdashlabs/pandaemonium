import tempfile
from pathlib import Path

import cv2
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

import main
from db.captures import ScanCapture
from db.engine import SessionFactory
from services.card_data import sync_cards
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.recognition_fixtures import IMAGE_SEEDS, FakeEmbedder, card_image, index_fixture_printings, photographed
from tests.scryfall_fixtures import DELVER, LLANOWAR, SOL_RING, FakeScryfall

ORIGIN = {"origin": "http://testserver"}


class DeckCheckTest(DatabaseTestCase):
    """A deck is checked by scanning its cards: nothing is booked, each card ticks a copy on the list."""

    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        main.app.state.embedder = FakeEmbedder()
        index_fixture_printings(main.app.state.embedder)
        make_user("alice")
        make_user("bob")
        self.alice = signed_in("alice")
        self.elves = cv2.imencode(".jpg", photographed(card_image(IMAGE_SEEDS["m19"])))[1].tobytes()
        self.deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "modern"}).json()["id"]
        for oracle_id, board, quantity in ((LLANOWAR, "main", 2), (SOL_RING, "side", 1)):
            self.alice.put(f"/api/decks/{self.deck}/cards", json={"oracle_id": oracle_id, "board": board, "quantity": quantity})

    def tearDown(self):
        self.alice.close()
        super().tearDown()

    def start(self, include_side: bool = False) -> dict:
        response = self.alice.post(f"/api/decks/{self.deck}/checks", json={"include_side": include_side})
        self.assertEqual(201, response.status_code, response.text)
        return response.json()

    def line(self, check: dict, oracle_id: str) -> dict:
        return next(line for line in check["lines"] if line["card"]["oracle_id"] == oracle_id)

    def test_scanning_ticks_cards_without_booking_them(self):
        check = self.start()
        self.assertEqual((2, 0, 2, 0), (check["expected"], check["ticked"], check["missing"], check["extra"]))
        with self.alice.websocket_connect(f"/api/scan?check={check['id']}", headers=ORIGIN) as socket:
            answers = []
            for _ in range(3):
                socket.send_bytes(self.elves)
                answers.append(socket.receive_json())
        ticked = [card for answer in answers for card in answer["ticked"]]
        self.assertEqual([(LLANOWAR, 1)], [(card["card"]["oracle_id"], card["scanned"]) for card in ticked])
        self.assertEqual([], [card for answer in answers for card in answer["added"]])
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])
        now = self.alice.get(f"/api/checks/{check['id']}").json()
        self.assertEqual((1, 1), (now["ticked"], self.line(now, LLANOWAR)["missing"]))
        with SessionFactory() as session:
            capture = session.scalars(select(ScanCapture)).one()
        self.assertEqual(("checked", LLANOWAR, self.deck), (capture.outcome, capture.oracle_id, capture.deck_id))

    def test_missing_extra_and_accepted_cards_and_the_sideboard(self):
        check = self.start(include_side=True)
        self.assertEqual(3, check["expected"])
        self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": LLANOWAR})
        self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": DELVER})
        result = self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": DELVER}).json()
        delver, elves = self.line(result, DELVER), self.line(result, LLANOWAR)
        self.assertEqual((0, 2, 2), (delver["expected"], delver["scanned"], delver["extra"]))
        self.assertEqual((["main"], 1), (elves["boards"], elves["missing"]))
        self.assertEqual((2, 2), (result["missing"], result["extra"]))
        result = self.alice.delete(f"/api/checks/{check['id']}/ticks/{DELVER}").json()
        self.assertEqual(1, self.line(result, DELVER)["extra"])
        result = self.alice.put(f"/api/checks/{check['id']}/lines/{SOL_RING}/accepted", json={"accepted": True}).json()
        self.assertEqual((1, 1), (result["missing"], result["extra"]))
        self.assertEqual(409, self.alice.delete(f"/api/checks/{check['id']}/ticks/{SOL_RING}").status_code)

    def test_taking_scanned_cards_in_and_missing_cards_out(self):
        check = self.start()
        self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": DELVER})
        result = self.alice.post(f"/api/checks/{check['id']}/lines/{DELVER}/take-in").json()
        self.assertEqual((1, 1, 0), tuple(self.line(result, DELVER)[key] for key in ("expected", "scanned", "extra")))
        deck = self.alice.get(f"/api/decks/{self.deck}").json()
        self.assertIn((DELVER, "main", 1), [(line["card"]["oracle_id"], line["board"], line["quantity"]) for line in deck["cards"]])
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(DELVER, 1)], [(entry["card"]["oracle_id"], entry["quantity"]) for entry in entries])
        self.alice.post(f"/api/decks/{self.deck}/scan", json={"oracle_id": LLANOWAR})
        self.assertEqual(3, self.line(self.alice.get(f"/api/checks/{check['id']}").json(), LLANOWAR)["expected"])
        result = self.alice.post(f"/api/checks/{check['id']}/lines/{LLANOWAR}/take-out").json()
        self.assertEqual(2, self.line(result, LLANOWAR)["expected"])
        elves = [(entry["location_id"], entry["quantity"]) for entry in self.alice.get("/api/collection").json()["entries"]
                 if entry["card"]["oracle_id"] == LLANOWAR]
        self.assertEqual([(None, 1)], elves)
        self.assertEqual(409, self.alice.post(f"/api/checks/{check['id']}/lines/{SOL_RING}/take-in").status_code)
        self.assertEqual("check.nothingExtra",
                         self.alice.post(f"/api/checks/{check['id']}/lines/{DELVER}/take-in").json()["detail"])
        self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": LLANOWAR})
        self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": LLANOWAR})
        self.assertEqual("check.nothingMissing",
                         self.alice.post(f"/api/checks/{check['id']}/lines/{LLANOWAR}/take-out").json()["detail"])

    def test_a_check_pauses_finishes_into_the_history_and_can_be_discarded(self):
        check = self.start()
        self.assertEqual(check["id"], self.start(include_side=True)["id"])
        self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": LLANOWAR})
        finished = self.alice.post(f"/api/checks/{check['id']}/finish").json()
        self.assertIsNotNone(finished["finished_at"])
        self.assertEqual(409, self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": LLANOWAR}).status_code)
        history = self.alice.get(f"/api/decks/{self.deck}/checks").json()
        self.assertEqual([(check["id"], 1, 0)], [(entry["id"], entry["missing"], entry["extra"]) for entry in history])
        self.alice.put(f"/api/checks/{check['id']}/lines/{LLANOWAR}/accepted", json={"accepted": True})
        history = self.alice.get(f"/api/decks/{self.deck}/checks").json()
        self.assertEqual([(0, 0)], [(entry["missing"], entry["extra"]) for entry in history])
        again = self.start()
        self.assertNotEqual(check["id"], again["id"])
        self.assertEqual(204, self.alice.delete(f"/api/checks/{again['id']}").status_code)
        self.assertEqual(1, len(self.alice.get(f"/api/decks/{self.deck}/checks").json()))
        with self.assertRaises(WebSocketDisconnect), \
                self.alice.websocket_connect(f"/api/scan?check={check['id']}", headers=ORIGIN) as socket:
            socket.receive_json()

    def test_checks_are_private(self):
        check = self.start()
        bob = signed_in("bob")
        for response in (bob.get(f"/api/checks/{check['id']}"), bob.post(f"/api/decks/{self.deck}/checks", json={}),
                         bob.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": LLANOWAR}),
                         bob.delete(f"/api/checks/{check['id']}"), bob.get(f"/api/decks/{self.deck}/checks")):
            self.assertEqual(404, response.status_code)
        self.assertEqual(404, self.alice.post(f"/api/checks/{check['id']}/ticks", json={"oracle_id": "nope"}).status_code)
        bob.close()

    def test_a_paired_phone_scans_into_the_check(self):
        check = self.start()
        token = self.alice.post("/api/scan/pairings").json()["token"]
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            watch.send_text(f'{{"target": {{"location": null, "deck": null, "check": {check["id"]}}}}}')
            with app_client().websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                phone.receive_json()
                watch.receive_json()
                answers = []
                for _ in range(3):
                    phone.send_bytes(self.elves)
                    answers.append(phone.receive_json())
        self.assertEqual([0, 0, 1], [answer["added"] for answer in answers])
        self.assertEqual(1, self.alice.get(f"/api/checks/{check['id']}").json()["ticked"])
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])

    def test_a_discarded_check_a_phone_scans_for_refuses_frames_without_breaking_the_pairing(self):
        check = self.start()
        token = self.alice.post("/api/scan/pairings").json()["token"]
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            watch.send_text(f'{{"target": {{"location": null, "deck": null, "check": {check["id"]}}}}}')
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                phone.receive_json()
                watch.receive_json()
                self.assertEqual(204, self.alice.delete(f"/api/checks/{check['id']}").status_code)
                phone.send_bytes(self.elves)
                self.assertEqual({"type": "error", "detail": "check.notFound", "decided": []}, phone.receive_json())
                watch.receive_json()
            watch.receive_json()
            watch.send_text('{"foil": "yes"}')
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                self.assertEqual("paired", phone.receive_json()["type"])
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])
        phone_client.close()
