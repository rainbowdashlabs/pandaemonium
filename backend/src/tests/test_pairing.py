import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
from sqlalchemy import update
from starlette.websockets import WebSocketDisconnect

import main
from db.engine import SessionFactory
from db.users import AppUser
from services.card_data import sync_cards
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.recognition_fixtures import IMAGE_SEEDS, FakeEmbedder, card_image, index_fixture_printings, photographed
from tests.scryfall_fixtures import LLANOWAR, FakeScryfall
from web.pairing import PAIRINGS, for_phone

ORIGIN = {"origin": "http://testserver"}


class PairingTest(DatabaseTestCase):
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

    def tearDown(self):
        self.alice.close()
        super().tearDown()

    def pair(self) -> str:
        response = self.alice.post("/api/scan/pairings")
        self.assertEqual(201, response.status_code, response.text)
        return response.json()["token"]

    def test_the_phone_scans_for_the_watching_page_at_its_target(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            self.assertEqual({"type": "phone", "connected": False}, watch.receive_json())
            watch.send_text(f'{{"target": {{"location": {box}, "deck": null}}}}')
            watch.send_text('{"printing": "keep"}')
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                self.assertEqual({"type": "paired", "user": "alice"}, phone.receive_json())
                self.assertEqual({"type": "phone", "connected": True}, watch.receive_json())
                answers = []
                for _ in range(3):
                    phone.send_bytes(self.elves)
                    answers.append(phone.receive_json())
                seen = [watch.receive_json() for _ in range(3)]
            self.assertEqual([for_phone(answer) for answer in seen], answers)
            self.assertEqual([0, 0, 1], [answer["added"] for answer in answers])
            self.assertEqual("Llanowar Elves", answers[-1]["slots"][0]["name"])
            self.assertNotIn("entry_id", str(answers))
            self.assertEqual(LLANOWAR, seen[-1]["added"][0]["card"]["oracle_id"])
            self.assertEqual({"type": "phone", "connected": False}, watch.receive_json())
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(LLANOWAR, box, "m19")], [(entry["card"]["oracle_id"], entry["location_id"], entry["set_code"])
                                                    for entry in entries])

    def test_unknown_tokens_foreign_pages_and_foreign_targets_are_refused(self):
        token = self.pair()
        for path, client in ((f"/api/scan/phone?pairing=wrong", app_client()), (f"/api/scan/watch?pairing={token}", app_client())):
            with self.assertRaises(WebSocketDisconnect) as raised, client.websocket_connect(path, headers=ORIGIN) as socket:
                socket.receive_json()
            self.assertEqual(1008, raised.exception.code, path)
        bob = signed_in("bob")
        theirs = bob.post("/api/locations", json={"name": "Bob's"}).json()["id"]
        with self.assertRaises(WebSocketDisconnect) as raised, \
                bob.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as socket:
            socket.receive_json()
        self.assertEqual(1008, raised.exception.code)
        self.assertEqual(404, bob.delete(f"/api/scan/pairings/{token}").status_code)
        bob.close()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            watch.send_text(f'{{"target": {{"location": {theirs}, "deck": null}}}}')
            with self.assertRaises(WebSocketDisconnect) as raised:
                watch.receive_json()
        self.assertEqual(1008, raised.exception.code)
        self.assertEqual(401, app_client().post("/api/scan/pairings").status_code)

    def test_ending_the_pairing_or_deactivating_the_user_stops_the_phone(self):
        token = self.pair()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch, \
                app_client().websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
            watch.receive_json()
            phone.receive_json()
            watch.receive_json()
            self.assertEqual(204, self.alice.delete(f"/api/scan/pairings/{token}").status_code)
            self.assertEqual({"type": "closed"}, watch.receive_json())
            phone.send_bytes(self.elves)
            self.assertEqual({"type": "closed"}, phone.receive_json())
        self.assertIsNone(PAIRINGS.find(token))
        second = self.pair()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={second}", headers=ORIGIN) as watch, \
                app_client().websocket_connect(f"/api/scan/phone?pairing={second}", headers=ORIGIN) as phone:
            watch.receive_json()
            phone.receive_json()
            with SessionFactory.begin() as session:
                session.execute(update(AppUser).where(AppUser.username == "alice").values(active=False))
            phone.send_bytes(self.elves)
            self.assertEqual({"type": "closed"}, phone.receive_json())

    def test_one_phone_at_a_time_and_only_while_the_page_watches(self):
        token = self.pair()
        with self.assertRaises(WebSocketDisconnect) as raised, \
                app_client().websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
            phone.receive_json()
        self.assertEqual(1008, raised.exception.code)
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch, \
                app_client().websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
            watch.receive_json()
            phone.receive_json()
            with self.assertRaises(WebSocketDisconnect) as raised, \
                    app_client().websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as second:
                second.receive_json()
            self.assertEqual(1008, raised.exception.code)

    def test_signing_the_page_out_stops_the_phone(self):
        token = self.pair()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch, \
                app_client().websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
            watch.receive_json()
            phone.receive_json()
            self.assertEqual(204, self.alice.post("/api/auth/logout").status_code)
            phone.send_bytes(self.elves)
            self.assertEqual({"type": "closed"}, phone.receive_json())

    def test_an_unused_code_expires_even_while_the_page_watches(self):
        token = self.pair()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            PAIRINGS.find(token).expires_at = datetime.now(UTC) - timedelta(seconds=1)
            with self.assertRaises(WebSocketDisconnect) as raised, \
                    app_client().websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                phone.receive_json()
            self.assertEqual(1008, raised.exception.code)
            self.assertEqual({"type": "closed"}, watch.receive_json())

    def test_the_page_leaving_ends_the_pairing(self):
        token = self.pair()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
        self.assertIsNone(PAIRINGS.find(token))
