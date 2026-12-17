import tempfile
from unittest import mock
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
from recognition.templates import GRID
from tests.scryfall_fixtures import LLANOWAR, FakeScryfall
from tests.sheet_fixtures import photograph as photograph_sheet, render_sheet
from web.settings import settings

ORIGIN = {"origin": "http://testserver"}


class ScanSocketTest(DatabaseTestCase):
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

    def test_a_held_card_is_added_once_at_the_location(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        with self.alice.websocket_connect(f"/api/scan?location={box}", headers=ORIGIN) as socket:
            messages = []
            for _ in range(5):
                socket.send_bytes(self.elves)
                messages.append(socket.receive_json())
        self.assertEqual(["frame", "frame", "added", "frame", "frame"], [message["type"] for message in messages])
        self.assertEqual(LLANOWAR, messages[2]["card"]["oracle_id"])
        self.assertEqual(4, len(messages[0]["corners"]))
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(LLANOWAR, 1, box, "m19")],
                         [(entry["card"]["oracle_id"], entry["quantity"], entry["location_id"], entry["set_code"])
                          for entry in entries])

    def test_unreadable_frames_are_reported_and_the_scan_goes_on(self):
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_bytes(b"not an image")
            self.assertEqual("recognition.unreadable", socket.receive_json()["detail"])
            socket.send_bytes(self.elves)
            self.assertEqual("frame", socket.receive_json()["type"])

    def test_refuses_foreign_origins_anonymous_users_and_foreign_locations(self):
        bob = signed_in("bob")
        theirs = bob.post("/api/locations", json={"name": "Bob's"}).json()["id"]
        bob.close()
        for client, path, headers in (
            (self.alice, "/api/scan", {"origin": "https://evil.example"}),
            (self.alice, "/api/scan", {}),
            (app_client(), "/api/scan", ORIGIN),
            (self.alice, f"/api/scan?location={theirs}", ORIGIN),
        ):
            with self.assertRaises(WebSocketDisconnect) as raised, client.websocket_connect(path, headers=headers) as socket:
                socket.receive_json()
            self.assertEqual(1008, raised.exception.code, (path, headers))

    def test_a_deactivated_user_is_cut_off_mid_scan(self):
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_bytes(self.elves)
            socket.receive_json()
            with SessionFactory.begin() as session:
                session.execute(update(AppUser).where(AppUser.username == "alice").values(active=False))
            socket.send_bytes(self.elves)
            with self.assertRaises(WebSocketDisconnect) as raised:
                socket.receive_json()
        self.assertEqual(1008, raised.exception.code)

    def test_an_uncertain_card_goes_to_review_with_three_candidates(self):
        frame = self.elves
        with mock.patch.object(settings, "recognition_min_margin", 2.0), \
                self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            messages = []
            for _ in range(3):
                socket.send_bytes(frame)
                messages.append(socket.receive_json())
        self.assertEqual("review", messages[-1]["type"])
        self.assertEqual(3, len(messages[-1]["candidates"]))
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])

    def test_oversized_frames_text_messages_and_bad_locations_end_the_scan(self):
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_bytes(b"0" * 3_000_001)
            with self.assertRaises(WebSocketDisconnect) as raised:
                socket.receive_json()
        self.assertEqual(1009, raised.exception.code)
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_text("hello")
            with self.assertRaises(WebSocketDisconnect) as raised:
                socket.receive_json()
        self.assertEqual(1008, raised.exception.code)
        with self.assertRaises(WebSocketDisconnect) as raised, \
                self.alice.websocket_connect("/api/scan?location=abc", headers=ORIGIN) as socket:
            socket.receive_json()
        self.assertEqual(1008, raised.exception.code)

    def test_a_location_deleted_mid_scan_is_reported(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        with self.alice.websocket_connect(f"/api/scan?location={box}", headers=ORIGIN) as socket:
            socket.send_bytes(self.elves)
            socket.receive_json()
            self.assertEqual(204, self.alice.delete(f"/api/locations/{box}").status_code)
            socket.send_bytes(self.elves)
            socket.receive_json()
            socket.send_bytes(self.elves)
            self.assertEqual({"type": "error", "detail": "location.notFound"}, socket.receive_json())

    def test_an_origin_allowed_in_the_settings_may_scan(self):
        with mock.patch.object(settings, "cors_origins", "https://cards.example"):
            with self.alice.websocket_connect("/api/scan", headers={"origin": "https://cards.example"}) as socket:
                socket.send_bytes(self.elves)
                self.assertEqual("frame", socket.receive_json()["type"])

    def test_setup_mode_answers_with_checks_and_adds_nothing(self):
        frame = cv2.imencode(".jpg", photograph_sheet(render_sheet(GRID, {}), size=(1600, 900), tilt=0.03))[1].tobytes()
        with self.alice.websocket_connect("/api/scan?mode=setup", headers=ORIGIN) as socket:
            socket.send_bytes(frame)
            message = socket.receive_json()
            socket.send_bytes(self.elves)
            missing = socket.receive_json()
        self.assertEqual("setup", message["type"])
        self.assertTrue(message["ready"], message["checks"])
        self.assertEqual(6, len(message["slots"]))
        self.assertEqual([{"code": "setup.sheet", "status": "bad", "params": {}}], missing["checks"])
        self.assertEqual(0, self.alice.get("/api/collection").json()["total_entries"])
