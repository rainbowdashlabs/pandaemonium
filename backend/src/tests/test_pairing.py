import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
from sqlalchemy import update
from starlette.websockets import WebSocketDisconnect

import main
from db.engine import SessionFactory
from db.pairings import StoredPairing
from db.users import AppUser
from services.card_data import sync_cards
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.recognition_fixtures import IMAGE_SEEDS, FakeEmbedder, card_image, index_fixture_printings, photographed
from tests.scryfall_fixtures import LLANOWAR, FakeScryfall
from web.pairing import PAIRINGS, for_phone, rtc_message
from web.settings import Settings

ORIGIN = {"origin": "http://testserver"}


class PairingCase(DatabaseTestCase):
    """Alice with a fixture card index and a photographed card, ready to pair a phone."""

    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        main.app.state.embedder = FakeEmbedder()
        index_fixture_printings(main.app.state.embedder)
        PAIRINGS.forget()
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


class PairingTest(PairingCase):
    def test_the_phone_scans_for_the_watching_page_at_its_target(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            self.assertEqual({"type": "phone", "connected": False}, watch.receive_json())
            watch.send_text(f'{{"target": {{"location": {box}, "deck": null}}}}')
            watch.send_text('{"printing": "keep"}')
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                paired = phone.receive_json()
                self.assertEqual(("paired", "alice"), (paired["type"], paired["user"]))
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

    def test_the_pairing_outlives_the_page_and_ends_once_the_phone_is_gone(self):
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            phone = phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN).__enter__()
            phone.receive_json()
            watch.receive_json()
        self.assertIsNotNone(PAIRINGS.find(token))
        current = self.alice.get("/api/scan/pairings/current").json()
        self.assertEqual((token, True), (current["token"], current["phone_connected"]))
        phone.send_bytes(self.elves)
        self.assertEqual("frame", phone.receive_json()["type"])
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            self.assertEqual({"type": "phone", "connected": True}, watch.receive_json())
        phone.__exit__(None, None, None)
        pairing = PAIRINGS.find(token)
        self.assertIsNotNone(pairing)
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as back:
                self.assertEqual("paired", back.receive_json()["type"])
        for _ in range(100):
            if not pairing.phone_connected and pairing.phone_left_at is not None:
                break
            time.sleep(0.01)
        pairing.phone_left_at = datetime.now(UTC) - timedelta(hours=13)
        self.assertIsNone(PAIRINGS.find(token))
        self.assertEqual(404, self.alice.get("/api/scan/pairings/current").status_code)
        phone_client.close()


class PhoneGoodbyeTest(PairingCase):
    def test_a_phone_gone_quietly_may_come_back_hours_later_and_a_goodbye_ends_it(self):
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                phone.receive_json()
        pairing = PAIRINGS.find(token)
        for _ in range(100):
            if pairing.phone_left_at is not None:
                break
            time.sleep(0.01)
        pairing.phone_left_at = datetime.now(UTC) - timedelta(hours=3)
        with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
            self.assertEqual("paired", phone.receive_json()["type"])
            phone.send_text('{"type": "leave"}')
            with self.assertRaises(WebSocketDisconnect):
                phone.receive_json()
        self.assertIsNone(PAIRINGS.find(token))
        phone_client.close()


class RestartTest(PairingCase):
    """Pairings are stored, so a restart of the server (memory forgotten) keeps them going."""

    def wait_until_left(self, token: str) -> None:
        for _ in range(100):
            pairing = PAIRINGS.find(token)
            if pairing is not None and pairing.phone_left_at is not None:
                return
            time.sleep(0.01)

    def test_a_pairing_comes_back_after_a_restart_with_its_target_and_settings(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            watch.send_text(f'{{"target": {{"location": {box}, "deck": null}}}}')
            watch.send_text('{"foil": "yes"}')
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                phone.receive_json()
                watch.receive_json()
        self.wait_until_left(token)
        PAIRINGS.forget()
        current = self.alice.get("/api/scan/pairings/current").json()
        self.assertEqual((token, False), (current["token"], current["phone_connected"]))
        restored = PAIRINGS.find(token)
        self.assertEqual((box, None, True), (restored.location_id, restored.deck_id, restored.booking.foil))
        with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
            self.assertEqual("paired", phone.receive_json()["type"])
            phone.send_bytes(self.elves)
            self.assertEqual("frame", phone.receive_json()["type"])
        phone_client.close()

    def test_a_phone_connected_when_the_server_stopped_counts_as_gone_since_the_restart(self):
        token = self.pair()
        pairing = PAIRINGS.find(token)
        pairing.phone_seen = True
        PAIRINGS.save(pairing)
        PAIRINGS.forget()
        restored = PAIRINGS.find(token)
        self.assertIsNotNone(restored.phone_left_at)
        self.assertFalse(restored.phone_connected)
        with SessionFactory() as session:
            self.assertEqual(restored.phone_left_at, session.get(StoredPairing, token).phone_left_at)

    def test_ended_and_expired_pairings_do_not_come_back(self):
        ended = self.pair()
        self.assertEqual(204, self.alice.delete(f"/api/scan/pairings/{ended}").status_code)
        unused = self.pair()
        PAIRINGS.forget()
        with SessionFactory.begin() as session:
            session.execute(update(StoredPairing).where(StoredPairing.token == unused)
                            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        self.assertIsNone(PAIRINGS.find(ended))
        self.assertIsNone(PAIRINGS.find(unused))
        with SessionFactory() as session:
            self.assertEqual(0, session.query(StoredPairing).count())
        self.assertEqual(404, self.alice.get("/api/scan/pairings/current").status_code)

    def test_signing_out_after_a_restart_still_stops_the_phone(self):
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                phone.receive_json()
        self.wait_until_left(token)
        PAIRINGS.forget()
        self.alice.post("/api/auth/logout")
        with phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
            phone.receive_json()
            phone.send_bytes(self.elves)
            self.assertEqual({"type": "closed"}, phone.receive_json())
        phone_client.close()


class LivePictureTest(PairingCase):
    """WebRTC messages for the live picture pass between the phone and the page they name; nothing else does."""

    def connect(self, token: str, phone_client):
        return phone_client.websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN)

    def test_offer_answer_and_candidates_pass_between_page_and_phone(self):
        response = self.alice.post("/api/scan/pairings")
        self.assertEqual([{"urls": "stun:stun.cloudflare.com:3478"}], response.json()["ice_servers"])
        token = response.json()["token"]
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            with self.connect(token, phone_client) as phone:
                self.assertEqual([{"urls": "stun:stun.cloudflare.com:3478"}], phone.receive_json()["ice_servers"])
                watch.receive_json()
                watch.send_text('{"type": "rtc", "kind": "offer", "sdp": "v=0 offer", "extra": "dropped", "peer": "forged"}')
                offer = phone.receive_json()
                self.assertEqual(({"type": "rtc", "kind": "offer", "sdp": "v=0 offer"}, True),
                                 ({key: value for key, value in offer.items() if key != "peer"}, offer["peer"] != "forged"))
                phone.send_text('{"type": "rtc", "kind": "answer", "sdp": "v=0 answer", "peer": "%s"}' % offer["peer"])
                self.assertEqual({"type": "rtc", "kind": "answer", "sdp": "v=0 answer"}, watch.receive_json())
                phone.send_text('{"type": "rtc", "kind": "candidate", "peer": "%s", "candidate": {"candidate": "c", "sdpMid": "0", "sdpMLineIndex": 0}}'
                                % offer["peer"])
                self.assertEqual({"type": "rtc", "kind": "candidate", "candidate": {"candidate": "c", "sdpMid": "0", "sdpMLineIndex": 0}},
                                 watch.receive_json())
                phone.send_bytes(self.elves)
                self.assertEqual("frame", phone.receive_json()["type"])
                self.assertEqual("frame", watch.receive_json()["type"])
        phone_client.close()

    def test_each_page_gets_only_the_answers_meant_for_it(self):
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as first, \
                self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as second:
            first.receive_json()
            second.receive_json()
            with self.connect(token, phone_client) as phone:
                phone.receive_json()
                first.receive_json()
                second.receive_json()
                first.send_text('{"type": "rtc", "kind": "offer", "sdp": "one"}')
                second.send_text('{"type": "rtc", "kind": "offer", "sdp": "two"}')
                offers = {message["sdp"]: message["peer"] for message in (phone.receive_json(), phone.receive_json())}
                self.assertNotEqual(offers["one"], offers["two"])
                phone.send_text('{"type": "rtc", "kind": "answer", "sdp": "for two", "peer": "%s"}' % offers["two"])
                phone.send_text('{"type": "rtc", "kind": "answer", "sdp": "for one", "peer": "%s"}' % offers["one"])
                self.assertEqual("for two", second.receive_json()["sdp"])
                self.assertEqual("for one", first.receive_json()["sdp"])
        phone_client.close()

    def test_other_text_from_the_phone_ends_it_and_bad_signals_from_the_page_end_the_watch(self):
        token = self.pair()
        phone_client = app_client()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            with self.connect(token, phone_client) as phone:
                phone.receive_json()
                watch.receive_json()
                phone.send_text('{"type": "rtc", "kind": "answer", "sdp": "no peer"}')
                with self.assertRaises(WebSocketDisconnect):
                    phone.receive_json()
        phone_client.close()
        token = self.pair()
        with self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            watch.send_text('{"type": "rtc", "kind": "candidate", "candidate": {"candidate": 5}}')
            with self.assertRaises(WebSocketDisconnect):
                watch.receive_json()

    def test_signals_are_checked_field_by_field(self):
        self.assertIsNone(rtc_message({"type": "rtc", "kind": "hello"}, 10))
        self.assertIsNone(rtc_message({"type": "rtc", "kind": "answer"}, 10))
        self.assertIsNone(rtc_message({"type": "rtc", "kind": "candidate", "candidate": {"candidate": "c", "sdpMLineIndex": True}}, 10))
        self.assertIsNone(rtc_message({"type": "rtc", "kind": "bye", "peer": "x" * 33}, 10))
        self.assertEqual({"type": "rtc", "kind": "bye", "peer": "p"}, rtc_message({"type": "rtc", "kind": "bye", "peer": "p"}, 10))
        self.assertIsNone(rtc_message({"type": "rtc", "kind": "bye"}, 17000))

    def test_a_broken_ice_setting_stops_the_start(self):
        with self.assertRaises(ValueError):
            Settings(rtc_ice_servers="[{urls: stun}]")
        with self.assertRaises(ValueError):
            Settings(rtc_ice_servers='[{"url": "stun:x"}]')
        self.assertEqual([{"urls": ["stun:a", "turn:b"]}], Settings(rtc_ice_servers='[{"urls": ["stun:a", "turn:b"]}]').ice_servers)
