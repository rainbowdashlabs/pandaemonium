import unittest
import tempfile
from unittest import mock
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy import delete, update
from starlette.websockets import WebSocketDisconnect

import main
from web.scan import details
from recognition.results import Recognition
from db.engine import SessionFactory
from db.cards import PrintingEmbedding
from db.users import AppUser
from services.card_data import sync_cards
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.recognition_fixtures import IMAGE_SEEDS, FakeEmbedder, card_image, index_fixture_printings, photographed
from recognition.templates import GRID
from tests.test_name_match import FakeReader
from tests.scryfall_fixtures import DELVER, GERMAN_ELVES, LLANOWAR, FakeScryfall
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
        with self.alice.websocket_connect(f"/api/scan?location={box}&printing=keep", headers=ORIGIN) as socket:
            messages = []
            for _ in range(5):
                socket.send_bytes(self.elves)
                messages.append(socket.receive_json())
        self.assertEqual([0, 0, 1, 0, 0], [len(message["added"]) for message in messages])
        self.assertEqual(LLANOWAR, messages[2]["added"][0]["card"]["oracle_id"])
        self.assertIsNone(messages[0]["template"])
        self.assertEqual(["seen", "seen", "counted", "counted", "counted"],
                         [message["slots"][0]["status"] for message in messages])
        self.assertEqual(4, len(messages[0]["slots"][0]["corners"]))
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(LLANOWAR, 1, box, "m19")],
                         [(entry["card"]["oracle_id"], entry["quantity"], entry["location_id"], entry["set_code"])
                          for entry in entries])

    def test_without_keeping_printings_cards_are_booked_without_one(self):
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            for _ in range(3):
                socket.send_bytes(self.elves)
                message = socket.receive_json()
        self.assertFalse(message["added"][0]["card"]["basic_land"])
        self.assertIsNone(message["added"][0]["set_code"])
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(LLANOWAR, None)], [(entry["card"]["oracle_id"], entry["printing_id"]) for entry in entries])

    def test_switching_the_printing_mode_keeps_the_counted_cards(self):
        sheet = render_sheet(GRID, {0: card_image(IMAGE_SEEDS["m19"])})
        frame = cv2.imencode(".jpg", photograph_sheet(sheet, size=(1600, 900), tilt=0.03))[1].tobytes()
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            added = []
            for index in range(6):
                if index == 3:
                    socket.send_text('{"printing": "keep"}')
                socket.send_bytes(frame)
                added += socket.receive_json()["added"]
            socket.send_text('{"printing": "sometimes"}')
            with self.assertRaises(WebSocketDisconnect) as raised:
                socket.receive_json()
        self.assertEqual(1008, raised.exception.code)
        self.assertEqual([None], [card["set_code"] for card in added])

    def test_scanning_into_a_deck_takes_the_copy_from_the_stock(self):
        deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()["id"]
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        self.alice.post("/api/collection", json={"oracle_id": LLANOWAR, "location_id": box, "quantity": 2})
        with self.alice.websocket_connect(f"/api/scan?deck={deck}", headers=ORIGIN) as socket:
            added = []
            for _ in range(3):
                socket.send_bytes(self.elves)
                added += socket.receive_json()["added"]
        self.assertEqual({"location_id": box, "printing_id": None, "foil": False}, added[0]["source"])
        cards = self.alice.get(f"/api/decks/{deck}").json()["cards"]
        self.assertEqual([(LLANOWAR, "main", 1)], [(card["card"]["oracle_id"], card["board"], card["quantity"]) for card in cards])
        entries = {entry["location"]: entry["quantity"] for entry in self.alice.get("/api/collection").json()["entries"]}
        self.assertEqual({"Box": 1, "Elves": 1}, entries)

    def test_a_foreign_deck_cannot_be_scanned_into(self):
        bob = signed_in("bob")
        deck = bob.post("/api/decks", json={"name": "Bob's", "format": "commander"}).json()["id"]
        bob.close()
        with self.assertRaises(WebSocketDisconnect) as raised, \
                self.alice.websocket_connect(f"/api/scan?deck={deck}", headers=ORIGIN) as socket:
            socket.receive_json()
        self.assertEqual(1008, raised.exception.code)

    def test_a_german_printing_is_named_by_its_printed_name(self):
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        embedder = main.app.state.embedder
        with SessionFactory.begin() as session:
            session.execute(delete(PrintingEmbedding).where(PrintingEmbedding.scryfall_id == "66666666-6666-6666-6666-666666666666"))
            session.add(PrintingEmbedding(scryfall_id=GERMAN_ELVES, model=embedder.name, image_url="https://img/m19-elves-de.jpg",
                                          embedding=embedder.embed([card_image(IMAGE_SEEDS["m19"])])[0]))
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_bytes(self.elves)
            best = socket.receive_json()["slots"][0]["best"]
        self.assertEqual(("Llanowar Elves", "Elfen von Llanowar"), (best["name"], best["printed_name"]))

    def test_each_slot_carries_what_its_recognition_rests_on(self):
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_bytes(self.elves)
            details = socket.receive_json()["slots"][0]["details"]
        self.assertEqual("Llanowar Elves", details["candidates"][0]["name"])
        self.assertEqual({"name", "printed_name", "set_code", "similarity"}, set(details["candidates"][0]))
        self.assertGreaterEqual(details["margin"], 0)
        self.assertEqual({"candidates", "margin", "read_name", "read_confidence", "name_similarity", "read_collector",
                          "printing_read"}, set(details))

    def test_the_read_name_books_the_german_printing(self):
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        with mock.patch.object(main.app.state, "name_reader", FakeReader("Elfen von Llanowar"), create=True), \
                self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_text('{"printing": "keep"}')
            added = []
            for _ in range(3):
                socket.send_bytes(self.elves)
                added += socket.receive_json()["added"]
        self.assertEqual(["Elfen von Llanowar"], [card["card"]["printed_name"] for card in added])
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(GERMAN_ELVES, "de")], [(entry["printing_id"], entry["lang"]) for entry in entries])

    def test_the_foil_switch_books_foil_copies(self):
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_text('{"foil": "yes"}')
            added = []
            for _ in range(3):
                socket.send_bytes(self.elves)
                added += socket.receive_json()["added"]
        self.assertEqual([True], [card["foil"] for card in added])
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(LLANOWAR, True)], [(entry["card"]["oracle_id"], entry["foil"]) for entry in entries])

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
        self.assertEqual(1, len(messages[-1]["reviews"]))
        self.assertEqual(3, len(messages[-1]["reviews"][0]["candidates"]))
        self.assertEqual("review", messages[-1]["slots"][0]["status"])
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
            self.assertEqual({"type": "error", "detail": "location.notFound", "decided": [0]}, socket.receive_json())

    def test_an_origin_allowed_in_the_settings_may_scan(self):
        with mock.patch.object(settings, "cors_origins", "https://cards.example"):
            with self.alice.websocket_connect("/api/scan", headers={"origin": "https://cards.example"}) as socket:
                socket.send_bytes(self.elves)
                self.assertEqual("frame", socket.receive_json()["type"])

    def test_cards_on_a_grid_sheet_each_count_once_in_their_slot(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        sheet = render_sheet(GRID, {0: card_image(IMAGE_SEEDS["m19"]), 4: card_image(IMAGE_SEEDS["m19"])})
        frame = cv2.imencode(".jpg", photograph_sheet(sheet, size=(1600, 900), tilt=0.03))[1].tobytes()
        embedder = main.app.state.embedder
        with self.alice.websocket_connect(f"/api/scan?location={box}", headers=ORIGIN) as socket, \
                mock.patch.object(embedder, "embed", wraps=embedder.embed) as embed:
            messages = []
            for _ in range(5):
                socket.send_bytes(frame)
                messages.append(socket.receive_json())
        self.assertEqual("grid", messages[0]["template"])
        self.assertEqual([[], [], [0, 4], [], []], [[added["slot"] for added in message["added"]] for message in messages])
        self.assertEqual(["counted", "empty", "empty", "empty", "counted", "empty"],
                         [slot["status"] for slot in messages[-1]["slots"]])
        self.assertEqual(3, embed.call_count)
        self.assertEqual(2, self.alice.get("/api/collection").json()["entries"][0]["quantity"])

    def test_a_swapped_card_counts_and_a_sheet_lost_for_a_frame_counts_nothing_twice(self):
        def grid_frame(seed: int) -> bytes:
            sheet = render_sheet(GRID, {0: card_image(seed)})
            return cv2.imencode(".jpg", photograph_sheet(sheet, size=(1600, 900), tilt=0.03))[1].tobytes()

        elves, delver = grid_frame(IMAGE_SEEDS["m19"]), grid_frame(IMAGE_SEEDS["isd"])
        lost = cv2.imencode(".jpg", np.full((900, 1600, 3), 90, np.uint8))[1].tobytes()
        frames = [elves] * 3 + [lost] + [elves] * 3 + [delver] * 4
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            messages = []
            for frame in frames:
                socket.send_bytes(frame)
                messages.append(socket.receive_json())
        self.assertEqual(([], None), (messages[3]["slots"], messages[3]["template"]))
        added = [[card["card"]["oracle_id"] for card in message["added"]] for message in messages]
        self.assertEqual([[], [], [LLANOWAR], [], [], [], [], [], [], [], [DELVER]], added)

    def test_cards_taken_off_a_stack_count_one_by_one(self):
        def grid_frame(image) -> bytes:
            sheet = render_sheet(GRID, {0: image})
            return cv2.imencode(".jpg", photograph_sheet(sheet, size=(1600, 900), tilt=0.03))[1].tobytes()

        rng = np.random.default_rng(5)
        hand = rng.integers(60, 200, (680, 488, 3), dtype=np.uint8)
        elves, reaching = grid_frame(card_image(IMAGE_SEEDS["m19"])), grid_frame(hand)
        frames = [elves] * 4 + [reaching] + [elves] * 4
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            added = 0
            for frame in frames:
                socket.send_bytes(frame)
                added += len(socket.receive_json()["added"])
        self.assertEqual(2, added)
        self.assertEqual(2, self.alice.get("/api/collection").json()["entries"][0]["quantity"])

    def test_a_hand_moving_over_a_slot_is_never_taken_for_a_card(self):
        def grid_frame(image) -> bytes:
            sheet = render_sheet(GRID, {0: image})
            return cv2.imencode(".jpg", photograph_sheet(sheet, size=(1600, 900), tilt=0.03))[1].tobytes()

        hands = [grid_frame(card_image(seed)) for seed in range(20, 26)]
        embedder = main.app.state.embedder
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket, \
                mock.patch.object(embedder, "embed", wraps=embedder.embed) as embed:
            messages = []
            for frame in hands:
                socket.send_bytes(frame)
                messages.append(socket.receive_json())
        self.assertEqual([], [card for message in messages for card in message["added"] + message["reviews"]])
        self.assertLessEqual(embed.call_count, 1)
        self.assertEqual({"moving"}, {message["slots"][0]["status"] for message in messages[1:]})

    def test_a_shadow_passing_over_a_counted_card_does_not_count_it_again(self):
        sheet = render_sheet(GRID, {0: card_image(IMAGE_SEEDS["m19"])})
        shaded = sheet.copy()
        rect = GRID.slots[0]
        region = shaded[int(rect.y * 4):int((rect.y + rect.height) * 4), int(rect.x * 4):int((rect.x + rect.width) * 4)]
        region[:] = (region * 0.8).astype(np.uint8)
        normal, shadow = (cv2.imencode(".jpg", photograph_sheet(image, size=(1600, 900), tilt=0.03))[1].tobytes()
                          for image in (sheet, shaded))
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            added = 0
            for frame in [normal] * 3 + [shadow] * 2 + [normal] * 4:
                socket.send_bytes(frame)
                added += len(socket.receive_json()["added"])
        self.assertEqual(1, added)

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


class DetailsTest(unittest.TestCase):
    def test_details_carry_candidates_margin_and_the_read_name(self):
        recognition = Recognition(corners=None, candidates=[], margin=0.123456, read_name="Llanowar Elves",
                                  read_confidence=0.912345, name_similarity=1.0, read_collector="314/280 C / M19 DE",
                                  printing_read=True)
        self.assertEqual({"candidates": [], "margin": 0.1235, "read_name": "Llanowar Elves", "read_confidence": 0.9123,
                          "name_similarity": 1.0, "read_collector": "314/280 C / M19 DE", "printing_read": True},
                         details(recognition))
        self.assertEqual((None, None), tuple(details(Recognition(corners=None, candidates=[], margin=0.0))[key]
                                             for key in ("read_confidence", "name_similarity")))
