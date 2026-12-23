import asyncio
import contextlib
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import anyio.from_thread
from starlette.websockets import WebSocketDisconnect

import main
import web.sorter
from db.engine import SessionFactory
from db.sorters import Sorter
from recognition.foil import FoilVerdict
from services.card_data import sync_cards
from services.sorting import REST_BIN, REVIEW_BIN, bin_place
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import LLANOWAR, FakeScryfall
from web.sorter import SORTERS, SorterHub, token_hash

ORIGIN = {"origin": "http://testserver"}
FIRMWARE = {"type": "hello", "firmware": "1.0.0", "device": "AA:BB:CC:DD:EE:FF", "bins": 6, "homed": False}


class FakeScan:
    """Stands in for the scan's SheetScan and records which slots the session released."""

    def __init__(self):
        self.released: list[int] = []
        self.held: list[int] = []

    def release(self, slot: int) -> None:
        self.released.append(slot)

    def hold(self, slot: int) -> None:
        self.held.append(slot)

    def unhold(self, slot: int) -> None:
        self.held.remove(slot)


def frame(status: str, added: bool = False, review: bool = False) -> dict:
    """A scan answer for the feeder template with the field slot in `status`, and a decision on it if asked."""
    return {"type": "frame", "template": "feeder", "slots": [{"status": status}],
            "added": [{"slot": 0, "card": {"name": "Llanowar Elves"}}] if added else [], "ticked": [],
            "reviews": [{"slot": 0, "candidates": []}] if review else []}


class SorterCase(DatabaseTestCase):
    """Alice and Bob, and every client on one event loop, as in the server, so the hub's tasks and links meet."""

    def setUp(self):
        super().setUp()
        self.stack = contextlib.ExitStack()
        self.portal = self.stack.enter_context(anyio.from_thread.start_blocking_portal())
        self.pool = self.stack.enter_context(ThreadPoolExecutor(max_workers=2))
        self.stack.enter_context(mock.patch.object(web.sorter, "SORTERS", SorterHub()))
        self.stack.enter_context(mock.patch.object(web.sorter, "SETTLE_SECONDS", 0.0))
        self.stack.enter_context(mock.patch.object(web.sorter, "_needs_gloss", return_value=False))
        web.sorter.FRAME_OBSERVERS.append(web.sorter.SORTERS.observe)
        self.stack.callback(web.sorter.FRAME_OBSERVERS.remove, web.sorter.SORTERS.observe)
        make_user("alice")
        make_user("bob")
        self.alice = self.on_loop(signed_in("alice"))
        self.bob = self.on_loop(signed_in("bob"))

    def tearDown(self):
        for client in (self.alice, self.bob):
            client.close()
        self.stack.close()
        super().tearDown()

    def on_loop(self, client):
        client.portal = self.portal
        return client

    def device(self, headers: dict):
        return self.on_loop(app_client()).websocket_connect("/api/sorter/device", headers=headers)

    def pair(self) -> str:
        code = self.alice.post("/api/sorters/pairings").json()["code"]
        with self.device({"x-pairing-code": code}) as device:
            paired = device.receive_json()
        self.assertEqual("paired", paired["type"])
        return paired["token"]

    def hub(self) -> SorterHub:
        return web.sorter.SORTERS

    def wait_for(self, condition, seconds: float = 5.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.portal.call(condition):
                return
            time.sleep(0.01)
        self.fail("condition not reached")

    def observe(self, answer: dict, scan: FakeScan) -> None:
        user_id = self.portal.call(lambda: next(iter(self.hub().sessions)))
        self.portal.call(self.hub().observe, user_id, answer, scan)

    def answer(self, device, expected: str, **fields) -> dict:
        command = device.receive_json()
        self.assertEqual(expected, command["type"], command)
        device.send_json({"seq": command["seq"], "type": fields.pop("reply", "done"), **fields})
        return command


class SorterPairingTest(SorterCase):
    def test_a_pairing_code_pairs_one_sorter_once(self):
        code = self.alice.post("/api/sorters/pairings").json()["code"]
        with self.device({"x-pairing-code": code.lower()}) as device:
            paired = device.receive_json()
        with SessionFactory() as session:
            sorter = session.query(Sorter).one()
            self.assertEqual(token_hash(paired["token"]), sorter.token_hash)
            self.assertEqual("", sorter.name)
        with self.assertRaises(WebSocketDisconnect) as raised, self.device({"x-pairing-code": code}) as device:
            device.receive_json()
        self.assertEqual(1008, raised.exception.code)

    def test_unknown_tokens_and_codes_are_refused(self):
        for headers in ({"authorization": "Bearer wrong"}, {"x-pairing-code": "NOPE1234"}, {}):
            with self.assertRaises(WebSocketDisconnect) as raised, self.device(headers) as device:
                device.receive_json()
            self.assertEqual(1008, raised.exception.code, headers)

    def test_a_connected_sorter_shows_online_with_its_firmware_and_only_to_its_user(self):
        token = self.pair()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links) and bool(next(iter(self.hub().links.values())).hello))
            listed = self.alice.get("/api/sorters").json()
            self.assertEqual([(True, "1.0.0")], [(sorter["online"], sorter["firmware"]) for sorter in listed])
            self.assertEqual([], self.bob.get("/api/sorters").json())
            self.assertEqual(404, self.bob.post(f"/api/sorters/{listed[0]['id']}/commands", json={"type": "home"}).status_code)
        listed = self.alice.get("/api/sorters").json()
        self.assertFalse(listed[0]["online"])

    def test_removing_a_sorter_unpairs_it(self):
        token = self.pair()
        sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.assertEqual(204, self.alice.delete(f"/api/sorters/{sorter_id}").status_code)
            self.assertEqual({"type": "unpaired"}, device.receive_json())
        self.assertEqual([], self.alice.get("/api/sorters").json())


    def test_an_expired_code_pairs_nothing(self):
        code = self.alice.post("/api/sorters/pairings").json()["code"]
        self.portal.call(lambda: self.hub().codes.__setitem__(code, (self.hub().codes[code][0], datetime.now(UTC) - timedelta(seconds=1))))
        with self.assertRaises(WebSocketDisconnect) as raised, self.device({"x-pairing-code": code}) as device:
            device.receive_json()
        self.assertEqual(1008, raised.exception.code)

    def test_a_removed_sorter_coming_back_is_told_it_is_unpaired(self):
        token = self.pair()
        sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
        self.assertEqual(204, self.alice.delete(f"/api/sorters/{sorter_id}").status_code)
        with self.device({"authorization": f"Bearer {token}"}) as device:
            self.assertEqual({"type": "unpaired"}, device.receive_json())

    def test_other_users_can_neither_rename_nor_remove_a_sorter_and_names_must_not_be_blank(self):
        self.pair()
        sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
        self.assertEqual(404, self.bob.patch(f"/api/sorters/{sorter_id}", json={"name": "Mine"}).status_code)
        self.assertEqual(404, self.bob.delete(f"/api/sorters/{sorter_id}").status_code)
        self.assertEqual(422, self.alice.patch(f"/api/sorters/{sorter_id}", json={"name": "   "}).status_code)
        self.assertEqual("Keller", self.alice.patch(f"/api/sorters/{sorter_id}", json={"name": " Keller "}).json()["name"])

    def test_a_second_connection_replaces_the_first_and_status_updates_homing(self):
        token = self.pair()
        with self.device({"authorization": f"Bearer {token}"}) as first:
            first.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            old = self.portal.call(lambda: next(iter(self.hub().links.values())))
            with self.device({"authorization": f"Bearer {token}"}) as second:
                second.send_json(FIRMWARE | {"homed": True})
                self.wait_for(lambda: next(iter(self.hub().links.values())) is not old)
                self.wait_for(lambda: next(iter(self.hub().links.values())).hello.get("homed") is True)
                self.assertTrue(self.alice.get("/api/sorters").json()[0]["homed"])
                second.send_json({"type": "status", "homed": False, "drivers": True})
                self.wait_for(lambda: next(iter(self.hub().links.values())).hello.get("homed") is False)
                self.assertTrue(self.alice.get("/api/sorters").json()[0]["online"])


class SorterWatchTest(SorterCase):
    def test_the_page_sees_its_own_sorters_and_session_only(self):
        token = self.pair()
        with self.assertRaises(WebSocketDisconnect) as raised, self.alice.websocket_connect("/api/sorter/watch") as socket:
            socket.receive_json()
        self.assertEqual(1008, raised.exception.code)
        with self.assertRaises(WebSocketDisconnect) as raised, \
                self.on_loop(app_client()).websocket_connect("/api/sorter/watch", headers=ORIGIN) as socket:
            socket.receive_json()
        self.assertEqual(1008, raised.exception.code)
        with self.alice.websocket_connect("/api/sorter/watch", headers=ORIGIN) as alice_watch, \
                self.bob.websocket_connect("/api/sorter/watch", headers=ORIGIN) as bob_watch:
            self.assertEqual([False], [sorter["online"] for sorter in alice_watch.receive_json()["sorters"]])
            self.assertEqual({"type": "sorters", "sorters": []}, bob_watch.receive_json())
            with self.device({"authorization": f"Bearer {token}"}) as device:
                device.send_json(FIRMWARE)
                self.assertEqual([True], [sorter["online"] for sorter in alice_watch.receive_json()["sorters"]])
                sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
                self.alice.post("/api/sorter/session", json={"sorter_id": sorter_id})
                messages = [alice_watch.receive_json() for _ in range(2)]
                self.assertIn("session", [message["type"] for message in messages])
                self.answer(device, "home", reply="homed")


class ScanFramesReachTheSorterTest(SorterCase):
    def test_the_scan_socket_and_a_paired_phone_hand_their_answers_to_the_observers(self):
        seen = []

        def record(user_id, answer, scan, data, arrived_at):
            seen.append((user_id, answer["template"], hasattr(scan, "release")))

        answer = frame("seen") | {"width": 640, "height": 480, "slots": [{"status": "seen", "corners": [], "best": None}]}
        self.stack.enter_context(mock.patch.object(main.app.state, "embedder", object(), create=True))
        self.stack.enter_context(mock.patch("web.scan.name_check", return_value=None))
        self.stack.enter_context(mock.patch("web.pairing.name_check", return_value=None))
        web.sorter.FRAME_OBSERVERS.append(record)
        self.stack.callback(web.sorter.FRAME_OBSERVERS.remove, record)
        with mock.patch("web.scan.scan_frame", return_value=answer), \
                self.alice.websocket_connect("/api/scan", headers=ORIGIN) as scan:
            scan.send_bytes(b"jpeg")
            self.assertEqual("frame", scan.receive_json()["type"])
        token = self.alice.post("/api/scan/pairings").json()["token"]
        with mock.patch("web.pairing.scan_frame", return_value=answer), \
                self.alice.websocket_connect(f"/api/scan/watch?pairing={token}", headers=ORIGIN) as watch:
            watch.receive_json()
            with self.on_loop(app_client()).websocket_connect(f"/api/scan/phone?pairing={token}", headers=ORIGIN) as phone:
                phone.receive_json()
                phone.send_bytes(b"jpeg")
                phone.receive_json()
        self.assertEqual(2, len(seen))
        self.assertTrue(all(template == "feeder" and releasable for _, template, releasable in seen))


class SorterCommandTest(SorterCase):
    def test_commands_reach_the_sorter_checked_and_come_back_with_its_answer(self):
        token = self.pair()
        sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
        self.assertEqual(409, self.alice.post(f"/api/sorters/{sorter_id}/commands", json={"type": "home"}).status_code)
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            future = self.pool.submit(lambda: self.alice.post(
                    f"/api/sorters/{sorter_id}/commands", json={"type": "jog", "axis": "sled", "mm": 5}))
            command = self.answer(device, "jog", reply="jogged")
            self.assertEqual(("sled", 5), (command["axis"], command["mm"]))
            self.assertEqual("jogged", future.result(5).json()["type"])
            for bad in ({"type": "jog", "axis": "lever", "mm": 1}, {"type": "route", "row": 2, "column": 0},
                        {"type": "reboot"}, {"type": "jog", "axis": "sled", "mm": 500}):
                self.assertEqual(422, self.alice.post(f"/api/sorters/{sorter_id}/commands", json=bad).status_code, bad)
            future = self.pool.submit(lambda: self.alice.post(
                    f"/api/sorters/{sorter_id}/commands", json={"type": "home"}))
            self.answer(device, "home", reply="error", code="home_failed")
            refused = future.result(5)
            self.assertEqual((409, "sorter.device.home_failed"), (refused.status_code, refused.json()["detail"]))


class SorterSessionTest(SorterCase):
    def start(self, device) -> None:
        sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
        self.assertEqual(201, self.alice.post("/api/sorter/session", json={"sorter_id": sorter_id}).status_code)
        self.answer(device, "home", reply="homed")
        self.answer(device, "feed", reply="fed")
        self.wait_for(lambda: self.hub().sessions and next(iter(self.hub().sessions.values())).phase == "waiting")

    def running(self) -> dict:
        return self.alice.get("/api/sorter/session").json()

    def test_each_card_goes_to_its_bin_and_the_session_ends_with_an_empty_stack(self):
        token = self.pair()
        scan = FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.observe(frame("seen"), scan)
            self.observe(frame("review", review=True), scan)
            route = self.answer(device, "route", reply="ready")
            self.assertEqual(bin_place(REVIEW_BIN), (route["row"], route["column"]))
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            self.observe(frame("counted", added=True), scan)
            route = self.answer(device, "route", reply="ready")
            self.assertEqual(bin_place(REST_BIN), (route["row"], route["column"]))
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            counts = self.running()["counts"]
            self.assertEqual((1, 1), (counts[REVIEW_BIN], counts[REST_BIN]))
            self.assertEqual("Llanowar Elves", self.running()["last"]["card"]["name"])
            self.assertEqual((2, None), (self.running()["last"]["seq"], self.running()["last"]["deck_id"]))
            for _ in range(4):
                self.observe(frame("empty"), scan)
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            for _ in range(4):
                self.observe(frame("empty"), scan)
            self.wait_for(lambda: not self.hub().sessions)
        self.assertEqual([0, 0, 0], scan.released)
        self.assertEqual(404, self.alice.get("/api/sorter/session").status_code)

    def test_frames_of_other_templates_and_slots_do_not_drive_the_session(self):
        token = self.pair()
        scan = FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.observe(frame("counted", added=True) | {"template": "grid"}, scan)
            self.observe(frame("seen") | {"added": [{"slot": 3, "card": {}}]}, scan)
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).observations.empty())
            self.assertEqual("waiting", self.running()["phase"])

    def test_a_paused_session_holds_the_decided_card_until_resumed_and_stop_halts_the_sorter(self):
        token = self.pair()
        scan = FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.assertEqual("paused", self.alice.post("/api/sorter/session/pause").json()["state"])
            self.observe(frame("counted", added=True), scan)
            time.sleep(0.2)
            self.assertEqual("waiting", self.running()["phase"])
            self.assertEqual("running", self.alice.post("/api/sorter/session/resume").json()["state"])
            self.answer(device, "route", reply="ready")
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            future = self.pool.submit(lambda: self.alice.post("/api/sorter/session/stop"))
            self.answer(device, "stop", reply="stopped")
            self.assertEqual("stopped", future.result(5).json()["state"])
        self.assertEqual(404, self.alice.get("/api/sorter/session").status_code)

    def test_a_sorter_that_lost_its_homing_is_homed_again_before_the_bin(self):
        token = self.pair()
        scan = FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.observe(frame("counted", added=True), scan)
            self.answer(device, "route", reply="error", code="not_homed")
            self.answer(device, "home", reply="homed")
            self.answer(device, "route", reply="ready")
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            self.assertEqual(1, self.running()["counts"][REST_BIN])

    def test_a_decision_while_the_new_card_settles_counts_once_and_keeps_the_slot(self):
        token = self.pair()
        scan = FakeScan()
        with mock.patch.object(web.sorter, "SETTLE_SECONDS", 0.3), self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            released = list(scan.released)
            self.observe(frame("counted", added=True), scan)
            self.answer(device, "route", reply="ready")
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            self.observe(frame("counted", added=True), scan)
            route = self.answer(device, "route", reply="ready")
            self.assertEqual(bin_place(REST_BIN), (route["row"], route["column"]))
            self.assertEqual(released, scan.released)

    def test_a_card_that_could_not_be_booked_goes_to_review_with_its_problem(self):
        token = self.pair()
        scan = FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.observe({"type": "error", "detail": "recognition.unreadable"}, scan)
            self.observe({"type": "error", "detail": "collection.quantity", "decided": [0]}, scan)
            route = self.answer(device, "route", reply="ready")
            self.assertEqual(bin_place(REVIEW_BIN), (route["row"], route["column"]))
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            self.assertEqual("collection.quantity", self.running()["last"]["problem"])

    def test_an_error_on_every_frame_pauses_the_session_instead_of_sorting_the_stack_into_review(self):
        token = self.pair()
        scan = FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.observe({"type": "error", "detail": "location.notFound", "decided": [0]}, scan)
            for _ in range(3):
                self.observe({"type": "error", "detail": "check.finished", "decided": []}, scan)
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).reason == "location.notFound")
            self.assertEqual("paused", self.running()["state"])
            self.assertEqual([0] * 6, self.running()["counts"])

    def test_no_frames_and_a_jam_pause_the_session_and_resuming_goes_on(self):
        token = self.pair()
        scan = FakeScan()
        with mock.patch.object(web.sorter, "NO_FRAME_SECONDS", 0.2), mock.patch.object(web.sorter, "DECISION_SECONDS", 0.5), \
                self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).reason == "no_frames")
            self.assertEqual("running", self.alice.post("/api/sorter/session/resume").json()["state"])
            for _ in range(8):
                self.observe(frame("seen"), scan)
                time.sleep(0.08)
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).reason == "jam")
            self.alice.post("/api/sorter/session/resume")
            self.observe(frame("counted", added=True), scan)
            self.answer(device, "route", reply="ready")

    def test_a_user_pause_holds_the_refeed_of_an_empty_field_and_keeps_its_reason(self):
        token = self.pair()
        scan = FakeScan()
        with mock.patch.object(web.sorter, "NO_FRAME_SECONDS", 0.2), self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.alice.post("/api/sorter/session/pause")
            for _ in range(4):
                self.observe(frame("empty"), scan)
            time.sleep(0.5)
            self.assertEqual(("paused", "user"), (self.running()["state"], self.running()["reason"]))
            self.alice.post("/api/sorter/session/resume")
            self.answer(device, "feed", reply="fed")

    def test_losing_the_sorter_ends_its_session_offline(self):
        token = self.pair()
        with self.alice.websocket_connect("/api/sorter/watch", headers=ORIGIN) as watch:
            watch.receive_json()
            with self.device({"authorization": f"Bearer {token}"}) as device:
                device.send_json(FIRMWARE)
                watch.receive_json()
                self.start(device)
            self.wait_for(lambda: not self.hub().sessions)
            states = []
            while not states or states[-1] != "error":
                message = watch.receive_json()
                if message["type"] == "session":
                    states.append(message["state"])
            self.assertEqual("offline", message["reason"])

    def test_removing_a_sorter_ends_its_running_session(self):
        token = self.pair()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
            self.assertEqual(204, self.alice.delete(f"/api/sorters/{sorter_id}").status_code)
            self.assertEqual({"type": "unpaired"}, device.receive_json())
        self.wait_for(lambda: not self.hub().sessions)

    def test_a_second_scan_is_ignored_while_the_first_one_still_sends_frames(self):
        token = self.pair()
        first, second = FakeScan(), FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.observe(frame("seen"), first)
            self.observe(frame("counted", added=True), second)
            time.sleep(0.2)
            self.assertEqual("waiting", self.running()["phase"])
            self.observe(frame("counted", added=True), first)
            self.answer(device, "route", reply="ready")

    def test_a_session_sorts_by_its_plan_and_refuses_a_foreign_one(self):
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        plan = self.alice.post("/api/sort-plans", json={"name": "Typen", "bins": {"2": {"rules": [
            {"conditions": [{"kind": "type", "word": "Creature"}]}]}}}).json()["id"]
        token = self.pair()
        scan = FakeScan()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
            self.assertEqual(404, self.bob.post("/api/sorter/session",
                                                json={"sorter_id": sorter_id, "plan_id": plan}).status_code)
            bobs = self.bob.post("/api/sort-plans", json={"name": "Bob", "bins": {}}).json()["id"]
            self.assertEqual(404, self.alice.post("/api/sorter/session",
                                                  json={"sorter_id": sorter_id, "plan_id": bobs}).status_code)
            self.assertEqual(201, self.alice.post("/api/sorter/session",
                                                  json={"sorter_id": sorter_id, "plan_id": plan}).status_code)
            self.answer(device, "home", reply="homed")
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            elves = frame("counted", added=True)
            elves["added"][0]["card"] = {"oracle_id": LLANOWAR, "name": "Llanowar Elves"}
            self.observe(elves, scan)
            route = self.answer(device, "route", reply="ready")
            self.assertEqual(bin_place(2), (route["row"], route["column"]))

    def test_a_card_of_open_finish_is_looked_at_under_the_gloss_light_before_it_is_routed(self):
        token = self.pair()
        scan = FakeScan()
        checked = []

        def check(session, user_id, card, plain, glossed, reader, root):
            checked.append((plain, glossed))
            return replace(card, foil=True), FoilVerdict(True, "gloss")

        with mock.patch.object(web.sorter, "_needs_gloss", return_value=True), mock.patch.object(web.sorter, "check_foil", check), \
                mock.patch.object(web.sorter, "GLOSS_SETTLE_SECONDS", 0.0), self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            self.start(device)
            self.portal.call(self.hub().observe, self.portal.call(lambda: next(iter(self.hub().sessions))),
                             frame("counted", added=True), scan, b"plain")
            on = self.answer(device, "gloss", reply="ok")
            self.assertTrue(on["on"])
            self.portal.call(self.hub().observe, self.portal.call(lambda: next(iter(self.hub().sessions))),
                             frame("counted"), scan, b"glossed")
            off = self.answer(device, "gloss", reply="ok")
            self.assertFalse(off["on"])
            self.answer(device, "route", reply="ready")
            self.answer(device, "feed", reply="fed")
            self.wait_for(lambda: next(iter(self.hub().sessions.values())).phase == "waiting")
            self.assertEqual([(b"plain", b"glossed")], checked)
            self.assertEqual((True, "gloss"), (self.running()["last"]["foil"], self.running()["last"]["foil_source"]))

    def gloss_session(self, device):
        device.send_json(FIRMWARE)
        self.wait_for(lambda: bool(self.hub().links))
        self.start(device)
        return self.portal.call(lambda: next(iter(self.hub().sessions)))

    def test_only_a_frame_that_arrived_after_the_light_went_on_counts_and_the_slot_is_held_meanwhile(self):
        token = self.pair()
        scan = FakeScan()
        checked = []

        def check(session, user_id, card, plain, glossed, reader, root):
            checked.append((plain, glossed))
            return card, FoilVerdict(None, None)

        with mock.patch.object(web.sorter, "_needs_gloss", return_value=True), mock.patch.object(web.sorter, "check_foil", check), \
                mock.patch.object(web.sorter, "GLOSS_SETTLE_SECONDS", 0.05), self.device({"authorization": f"Bearer {token}"}) as device:
            user = self.gloss_session(device)
            self.portal.call(self.hub().observe, user, frame("counted", added=True), scan, b"plain")
            self.answer(device, "gloss", reply="ok")
            self.assertEqual([0], scan.held)
            early = self.portal.call(lambda: asyncio.get_running_loop().time() - 5.0)
            self.portal.call(self.hub().observe, user, frame("counted"), scan, b"stale", early)
            time.sleep(0.2)
            self.portal.call(self.hub().observe, user, frame("counted"), scan, b"fresh")
            self.answer(device, "gloss", reply="ok")
            self.answer(device, "route", reply="ready")
            self.portal.call(self.hub().observe, user, frame("counted"), scan, b"lit late", early)
            self.assertEqual([0], scan.held)
            time.sleep(0.1)
            self.portal.call(self.hub().observe, user, frame("counted"), scan, b"unlit")
            self.assertEqual([], scan.held)
            self.assertEqual([(b"plain", b"fresh")], checked)

    def test_a_refused_gloss_light_is_switched_off_and_sorting_goes_on(self):
        token = self.pair()
        scan = FakeScan()
        with mock.patch.object(web.sorter, "_needs_gloss", return_value=True), self.device({"authorization": f"Bearer {token}"}) as device:
            user = self.gloss_session(device)
            self.portal.call(self.hub().observe, user, frame("counted", added=True), scan, b"plain")
            self.answer(device, "gloss", reply="error", code="busy")
            off = self.answer(device, "gloss", reply="ok")
            self.assertFalse(off["on"])
            self.answer(device, "route", reply="ready")

    def test_a_stop_while_the_light_is_on_switches_it_off_and_ends_stopped(self):
        token = self.pair()
        scan = FakeScan()
        with mock.patch.object(web.sorter, "_needs_gloss", return_value=True), mock.patch.object(web.sorter, "GLOSS_WAIT_SECONDS", 30.0), \
                self.device({"authorization": f"Bearer {token}"}) as device:
            user = self.gloss_session(device)
            self.portal.call(self.hub().observe, user, frame("counted", added=True), scan, b"plain")
            self.answer(device, "gloss", reply="ok")
            future = self.pool.submit(lambda: self.alice.post("/api/sorter/session/stop"))
            commands = {device.receive_json()["type"] for _ in range(2)}
            self.assertEqual({"gloss", "stop"}, commands)

    def test_a_failing_sorter_ends_the_session_with_its_error(self):
        token = self.pair()
        with self.device({"authorization": f"Bearer {token}"}) as device:
            device.send_json(FIRMWARE)
            self.wait_for(lambda: bool(self.hub().links))
            sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
            self.alice.post("/api/sorter/session", json={"sorter_id": sorter_id})
            self.answer(device, "home", reply="error", code="home_failed")
            self.wait_for(lambda: not self.hub().sessions)

    def test_a_session_needs_a_connected_sorter_of_ones_own(self):
        self.pair()
        sorter_id = self.alice.get("/api/sorters").json()[0]["id"]
        self.assertEqual(409, self.alice.post("/api/sorter/session", json={"sorter_id": sorter_id}).status_code)
        self.assertEqual(404, self.bob.post("/api/sorter/session", json={"sorter_id": sorter_id}).status_code)
