import csv
import io
import tempfile
import time
import zipfile
from pathlib import Path
from unittest import mock

import cv2
from sqlalchemy import select

import main
from db.captures import ScanCapture
from db.collection import CollectionEntry
from db.engine import SessionFactory
from db.users import AppUser, Role
from services.capture_export import cell, file_name
from services.card_data import sync_cards
from services.rescan import RescanProgress, rescan_user
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.recognition_fixtures import IMAGE_SEEDS, FakeEmbedder, card_image, index_fixture_printings, photographed
from tests.scryfall_fixtures import LLANOWAR, SOL_RING, FakeScryfall
from web.settings import settings

ORIGIN = {"origin": "http://testserver"}


class CaptureCase(DatabaseTestCase):
    """Scans Llanowar Elves for alice and reads her captures back."""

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

    def scan(self, frames: int = 3) -> list[dict]:
        with self.alice.websocket_connect("/api/scan", headers=ORIGIN) as socket:
            socket.send_text('{"printing": "keep"}')
            messages = []
            for _ in range(frames):
                socket.send_bytes(self.elves)
                messages.append(socket.receive_json())
        return messages

    def captures(self) -> list[ScanCapture]:
        self.session.expire_all()
        return self.session.scalars(select(ScanCapture).order_by(ScanCapture.captured_at)).all()


class CaptureStoreTest(CaptureCase):
    def test_a_counted_card_is_kept_with_its_image_and_confidence(self):
        added = [card for message in self.scan() for card in message["added"]]
        capture, = self.captures()
        self.assertEqual(("counted", LLANOWAR, added[0]["entry_id"], "fake-model"),
                         (capture.outcome, capture.oracle_id, capture.entry_id, capture.model))
        self.assertEqual("66666666-6666-6666-6666-666666666666", capture.printing_id)
        self.assertGreater(capture.similarity, 0.9)
        self.assertIsNotNone(capture.margin)
        self.assertEqual(LLANOWAR, capture.candidates[0]["oracle_id"])
        image = cv2.imread(str(settings.captures_dir / capture.path))
        self.assertEqual((680, 488), image.shape[:2])
        around = cv2.imread(str(settings.captures_dir / capture.surround_path))
        self.assertTrue(capture.surround_path.endswith("-surround.jpg"))
        self.assertTrue(400 < around.shape[0] <= 720 and 300 < around.shape[1] < 1280)

    def test_a_review_is_kept_open_and_labelled_by_the_pick_or_the_dismissal(self):
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            reviews = [review for message in self.scan() for review in message["reviews"]]
        capture_id = reviews[0]["capture_id"]
        self.assertEqual(capture_id, reviews[0]["review_id"])
        self.assertEqual(["open"], [capture.outcome for capture in self.captures()])
        picked = self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "capture_id": capture_id})
        self.assertEqual(201, picked.status_code, picked.text)
        capture, = self.captures()
        self.assertEqual(("picked", SOL_RING, picked.json()["id"]), (capture.outcome, capture.oracle_id, capture.entry_id))
        again = self.alice.post(f"/api/captures/{capture_id}/dismiss")
        self.assertEqual((409, "capture.answered"), (again.status_code, again.json()["detail"]))

    def test_dismissing_labels_and_foreign_captures_are_missing(self):
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            capture_id = [review for message in self.scan() for review in message["reviews"]][0]["capture_id"]
        bob = signed_in("bob")
        self.assertEqual(404, bob.post(f"/api/captures/{capture_id}/dismiss").status_code)
        self.assertEqual(404, bob.post("/api/collection", json={"oracle_id": SOL_RING, "capture_id": capture_id}).status_code)
        bob.close()
        self.assertEqual(204, self.alice.post(f"/api/captures/{capture_id}/dismiss").status_code)
        self.assertEqual([("dismissed", None)], [(capture.outcome, capture.oracle_id) for capture in self.captures()])
        self.assertEqual(404, self.alice.post("/api/captures/not-a-uuid/dismiss").status_code)

    def test_nothing_is_kept_while_captures_are_off(self):
        with mock.patch.object(settings, "captures_enabled", False):
            self.scan()
        self.assertEqual([], self.captures())


class CaptureViewTest(CaptureCase):
    def test_the_user_sees_lists_and_deletes_only_own_captures(self):
        self.scan()
        page = self.alice.get("/api/captures").json()
        self.assertEqual((1, "counted", "Llanowar Elves"), (page["total"], page["captures"][0]["outcome"],
                                                            page["captures"][0]["card"]["name"]))
        self.assertGreater(page["used_bytes"], 1000)
        capture_id = page["captures"][0]["id"]
        image = self.alice.get(f"/api/captures/{capture_id}/image")
        self.assertEqual((200, "image/jpeg"), (image.status_code, image.headers["content-type"]))
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([capture_id], [entry["capture_id"] for entry in entries])
        self.assertEqual(1, self.alice.get("/api/captures", params={"oracle_id": LLANOWAR}).json()["total"])
        self.assertEqual(0, self.alice.get("/api/captures", params={"outcome": "open"}).json()["total"])
        self.assertEqual(422, self.alice.get("/api/captures", params={"outcome": "weird"}).status_code)
        bob = signed_in("bob")
        self.assertEqual(0, bob.get("/api/captures").json()["total"])
        self.assertEqual(404, bob.get(f"/api/captures/{capture_id}/image").status_code)
        self.assertEqual(404, bob.delete(f"/api/captures/{capture_id}").status_code)
        bob.close()
        kept = self.captures()[0]
        path, around = settings.captures_dir / kept.path, settings.captures_dir / kept.surround_path
        self.assertEqual(204, self.alice.delete(f"/api/captures/{capture_id}").status_code)
        self.assertFalse(path.exists() or around.exists())
        self.assertEqual([None], [entry["capture_id"] for entry in self.alice.get("/api/collection").json()["entries"]])

    def test_old_captures_can_be_deleted_at_once(self):
        self.scan()
        self.assertEqual({"deleted": 0}, self.alice.delete("/api/captures", params={"before": "2000-01-01T00:00:00Z"}).json())
        self.assertEqual({"deleted": 1}, self.alice.delete("/api/captures", params={"before": "2999-01-01T00:00:00Z"}).json())
        self.assertEqual([], self.captures())


class CaptureSafetyTest(CaptureCase):
    def test_an_unwritable_data_folder_scans_without_captures(self):
        with mock.patch("pathlib.Path.write_bytes", side_effect=OSError("disk full")):
            added = [card for message in self.scan() for card in message["added"]]
        self.assertEqual(1, len(added))
        self.assertEqual([], self.captures())

    def test_a_refused_booking_leaves_no_image_behind(self):
        box = self.alice.post("/api/locations", json={"name": "Box"}).json()["id"]
        with self.alice.websocket_connect(f"/api/scan?location={box}", headers=ORIGIN) as socket:
            socket.send_bytes(self.elves)
            socket.receive_json()
            self.alice.delete(f"/api/locations/{box}")
            for _ in range(2):
                socket.send_bytes(self.elves)
                last = socket.receive_json()
        self.assertEqual("error", last["type"])
        self.assertEqual([], self.captures())
        self.assertEqual([], list(settings.captures_dir.rglob("*.jpg")))

    def test_a_review_answered_twice_books_once(self):
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            capture_id = [review for message in self.scan() for review in message["reviews"]][0]["capture_id"]
        self.assertEqual(201, self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "capture_id": capture_id}).status_code)
        second = self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "capture_id": capture_id})
        self.assertEqual(409, second.status_code)
        self.assertEqual([1], [entry["quantity"] for entry in self.alice.get("/api/collection").json()["entries"]])

    def test_a_replaced_review_is_marked_superseded(self):
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            capture_id = [review for message in self.scan() for review in message["reviews"]][0]["capture_id"]
        self.assertEqual(204, self.alice.post(f"/api/captures/{capture_id}/supersede").status_code)
        self.assertEqual(["superseded"], [capture.outcome for capture in self.captures()])
        self.assertEqual(409, self.alice.post(f"/api/captures/{capture_id}/supersede").status_code)


class CaptureExportTest(CaptureCase):
    def test_labelled_scans_are_exported_by_card_name_with_a_manifest(self):
        self.scan()
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            reviews = [review for message in self.scan() for review in message["reviews"]]
        self.alice.post(f"/api/captures/{reviews[0]['capture_id']}/dismiss")
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            self.scan()
        response = self.alice.get("/api/captures/export")
        self.assertEqual((200, "application/zip"), (response.status_code, response.headers["content-type"]))
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        names = sorted(archive.namelist())
        self.assertEqual(["Llanowar Elves.jpg", "scans.csv"], [name for name in names if not name.startswith("_unbekannt/")])
        self.assertEqual(1, sum(1 for name in names if name.startswith("_unbekannt/")))
        manifest = list(csv.DictReader(io.StringIO(archive.read("scans.csv").decode())))
        self.assertEqual({"counted", "dismissed"}, {row["outcome"] for row in manifest})
        self.assertEqual("m19", next(row for row in manifest if row["outcome"] == "counted")["set"])

    def test_double_faced_and_odd_names_make_safe_file_names(self):
        self.assertEqual("Delver of Secrets", file_name("Delver of Secrets // Insectile Aberration"))
        self.assertEqual("Who What When", file_name("Who/What/When"))
        self.assertEqual(["'=SUM(A1)", "Sol Ring", "", "'-1"], [cell(value) for value in ("=SUM(A1)", "Sol Ring", None, -1)])


class RescanTest(CaptureCase):
    def wrongly_booked(self) -> ScanCapture:
        """A scanned Llanowar Elves booked as Sol Ring, as an older recognition might have done."""
        self.scan()
        with SessionFactory.begin() as session:
            capture = session.scalars(select(ScanCapture)).one()
            capture.oracle_id, capture.printing_id = SOL_RING, None
            entry = session.get(CollectionEntry, capture.entry_id)
            entry.oracle_id, entry.printing_id = SOL_RING, None
            return capture.id

    def rescan(self) -> None:
        rescan_user(SessionFactory, settings.captures_dir, main.app.state.embedder, None, self.user_id(), 0.05,
                    RescanProgress())

    def user_id(self) -> int:
        return self.session.scalar(select(AppUser.id).where(AppUser.username == "alice"))

    def test_a_rescan_finds_the_wrong_booking_and_applying_rebooks_it(self):
        capture_id = self.wrongly_booked()
        self.rescan()
        differing = self.alice.get("/api/captures", params={"rescan": "differs"}).json()["captures"]
        self.assertEqual([("Sol Ring", "Llanowar Elves")], [(item["card"]["name"], item["rescan_card"]["name"]) for item in differing])
        applied = self.alice.post(f"/api/captures/{capture_id}/apply")
        self.assertEqual(200, applied.status_code, applied.text)
        self.assertEqual(("applied", LLANOWAR), (applied.json()["rescan_state"], applied.json()["card"]["oracle_id"]))
        entries = self.alice.get("/api/collection").json()["entries"]
        self.assertEqual([(LLANOWAR, 1)], [(entry["card"]["oracle_id"], entry["quantity"]) for entry in entries])
        self.assertEqual(409, self.alice.post(f"/api/captures/{capture_id}/apply").status_code)
        self.rescan()
        self.assertEqual(["applied"], [capture.rescan_state for capture in self.captures()])

    def test_ignoring_and_applying_all_certain_ones(self):
        capture_id = self.wrongly_booked()
        self.rescan()
        self.assertEqual(204, self.alice.post(f"/api/captures/{capture_id}/ignore").status_code)
        self.rescan()
        self.assertEqual(["ignored"], [capture.rescan_state for capture in self.captures()])
        with SessionFactory.begin() as session:
            session.get(ScanCapture, capture_id).rescan_state = "differs"
        self.assertEqual({"applied": 1}, self.alice.post("/api/captures/apply-certain").json())

    def test_the_status_counts_differences_and_hits_on_picks(self):
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            capture_id = [review for message in self.scan() for review in message["reviews"]][0]["capture_id"]
        self.alice.post("/api/collection", json={"oracle_id": LLANOWAR, "capture_id": capture_id})
        self.rescan()
        status = self.alice.get("/api/captures/rescan").json()
        self.assertEqual((1, 1, 0, False), (status["hits"], status["picks"], status["differs"], status["running"]))

    def test_cards_picked_by_hand_are_never_rebooked_and_stay_misses(self):
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            capture_id = [review for message in self.scan() for review in message["reviews"]][0]["capture_id"]
        self.alice.post("/api/collection", json={"oracle_id": SOL_RING, "capture_id": capture_id})
        self.rescan()
        self.assertEqual(["differs"], [capture.rescan_state for capture in self.captures()])
        self.assertEqual({"applied": 0}, self.alice.post("/api/captures/apply-certain").json())
        refused = self.alice.post(f"/api/captures/{capture_id}/apply")
        self.assertEqual((409, "capture.picked"), (refused.status_code, refused.json()["detail"]))
        status = self.alice.get("/api/captures/rescan").json()
        self.assertEqual((0, 1), (status["hits"], status["picks"]))

    def test_starting_runs_in_the_background_once(self):
        self.scan()
        self.assertEqual(202, self.alice.post("/api/captures/rescan").status_code)
        for _ in range(100):
            status = self.alice.get("/api/captures/rescan").json()
            if not status["running"]:
                break
            time.sleep(0.05)
        self.assertEqual((1, 1, None), (status["done"], status["total"], status["error"]))


class AdminRescanTest(CaptureCase):
    def test_an_admin_rescans_everyones_scans_and_users_decide_on_their_own(self):
        self.scan()
        make_user("root", role=Role.ADMIN)
        admin = signed_in("root")
        self.assertEqual(403, self.alice.post("/api/admin/captures/rescan").status_code)
        self.assertEqual(202, admin.post("/api/admin/captures/rescan").status_code)
        for _ in range(100):
            status = admin.get("/api/admin/captures/rescan").json()
            if not status["running"]:
                break
            time.sleep(0.05)
        admin.close()
        self.assertEqual((1, 1, None), (status["done"], status["total"], status["error"]))
        self.assertEqual(["same"], [capture.rescan_state for capture in self.captures()])


class MoreCandidatesTest(CaptureCase):
    def review(self) -> dict:
        with mock.patch.object(settings, "recognition_min_margin", 2.0):
            return [review for message in self.scan() for review in message["reviews"]][0]

    def test_further_cards_leave_out_those_offered(self):
        review = self.review()
        offered = [card["oracle_id"] for card in review["candidates"]]
        more = self.alice.post(f"/api/captures/{review['capture_id']}/candidates", json={"exclude": offered[:1], "limit": 2})
        self.assertEqual(200, more.status_code, more.text)
        found = [card["oracle_id"] for card in more.json()]
        self.assertTrue(found)
        self.assertNotIn(offered[0], found)
        self.assertEqual({"oracle_id", "name", "similarity", "printing_id", "set_code", "image_normal", "basic_land",
                          "printed_name", "by_name"}, set(more.json()[0]))
        self.assertFalse(more.json()[0]["by_name"])
        similarities = [card["similarity"] for card in more.json()]
        self.assertEqual(sorted(similarities, reverse=True), similarities)

    def test_cards_named_like_the_read_name_come_first(self):
        review = self.review()
        capture = self.session.get(ScanCapture, review["capture_id"])
        capture.read_name = "Sol Rin"
        self.session.commit()
        more = self.alice.post(f"/api/captures/{review['capture_id']}/candidates", json={"exclude": [], "limit": 3}).json()
        self.assertEqual((SOL_RING, True), (more[0]["oracle_id"], more[0]["by_name"]))
        self.assertGreater(more[0]["similarity"], 0.75)
        self.assertFalse(more[-1]["by_name"])
        self.assertEqual(len({card["oracle_id"] for card in more}), len(more))
        again = self.alice.post(f"/api/captures/{review['capture_id']}/candidates",
                                json={"exclude": [SOL_RING], "limit": 3}).json()
        self.assertNotIn(SOL_RING, [card["oracle_id"] for card in again])

    def test_only_open_own_reviews(self):
        review = self.review()
        self.alice.post(f"/api/captures/{review['capture_id']}/dismiss")
        answered = self.alice.post(f"/api/captures/{review['capture_id']}/candidates", json={})
        self.assertEqual((409, "capture.answered"), (answered.status_code, answered.json()["detail"]))
        self.assertEqual(404, self.alice.post("/api/captures/00000000-0000-0000-0000-000000000000/candidates",
                                              json={}).status_code)
        self.assertEqual(422, self.alice.post(f"/api/captures/{review['capture_id']}/candidates", json={"limit": 50}).status_code)
        bob = signed_in("bob")
        self.assertEqual(404, bob.post(f"/api/captures/{review['capture_id']}/candidates", json={}).status_code)
        bob.close()

    def test_a_review_without_its_image_has_no_further_cards(self):
        review = self.review()
        for capture in self.captures():
            (settings.captures_dir / capture.path).unlink()
        missing = self.alice.post(f"/api/captures/{review['capture_id']}/candidates", json={})
        self.assertEqual((409, "capture.noImage"), (missing.status_code, missing.json()["detail"]))
