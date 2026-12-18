import io
import tempfile
import unittest
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from sqlalchemy import select, update

import main
from db.captures import ScanCapture
from db.cards import Printing
from db.engine import SessionFactory
from recognition.detection import CARD_HEIGHT, CARD_WIDTH, decode_image, find_card, guide_crop, surrounding, tighten
from recognition.capture_evaluation import evaluate_captures, report_captures
from recognition.evaluation import evaluate, report
from recognition.index import build_index, missing_embeddings, small_image_url
from recognition.ocr import NameCheck
from recognition.search import nearest_cards, recognise
from recognition.templates import SINGLE
from services.card_data import sync_cards
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.test_name_match import FakeReader
from tests.recognition_fixtures import (IMAGE_SEEDS, IMAGES, FakeEmbedder, card_image, index_fixture_printings,
                                        photographed)
from tests.scryfall_fixtures import DELVER, LLANOWAR, FakeScryfall
from tests.sheet_fixtures import photograph, render_sheet



class DetectionTest(unittest.TestCase):
    def test_finds_and_straightens_a_tilted_card(self):
        found = find_card(photographed(card_image(1)))
        self.assertIsNotNone(found)
        self.assertEqual((CARD_HEIGHT, CARD_WIDTH, 3), found.image.shape)
        self.assertEqual(4, len(found.corners))
        self.assertLess(abs(found.corners[0][0] - 480), 25)

    def difference(self, image: np.ndarray, card: np.ndarray) -> float:
        return float(np.mean(cv2.absdiff(image, card)))

    def test_straightens_the_card_content(self):
        card = card_image(1)
        found = find_card(photographed(card))
        self.assertLess(self.difference(found.image, card), 20)

    def test_turns_a_sideways_card_to_portrait_either_way_round(self):
        card = card_image(1)
        found = find_card(photographed(card, sideways=True))
        self.assertEqual((CARD_HEIGHT, CARD_WIDTH, 3), found.image.shape)
        self.assertLess(min(self.difference(found.image, card),
                            self.difference(cv2.rotate(found.image, cv2.ROTATE_180), card)), 20)

    def test_a_card_turned_45_degrees_has_four_distinct_corners(self):
        found = find_card(photographed(card_image(1), angle=45))
        self.assertIsNotNone(found)
        self.assertEqual(4, len({(round(x), round(y)) for x, y in found.corners}))

    def sleeved(self, card: np.ndarray, share: float = 0.06) -> np.ndarray:
        """The card cut out with a blue sleeve edge around it, scaled back to card size, as a loose crop looks."""
        pad_x, pad_y = int(CARD_WIDTH * share), int(CARD_HEIGHT * share)
        sleeve = cv2.copyMakeBorder(card, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_CONSTANT, value=(200, 120, 30))
        return cv2.resize(sleeve, (CARD_WIDTH, CARD_HEIGHT))

    def test_a_card_cut_out_with_its_sleeve_is_cut_again_at_its_own_edge(self):
        card = card_image(1)
        loose = self.sleeved(card)
        self.assertGreater(self.difference(loose, card), 20)
        self.assertLess(self.difference(tighten(loose), card), 12)

    def test_a_card_cut_out_right_stays_as_it_is(self):
        card = card_image(1)
        self.assertIs(card, tighten(card))
        plain = np.full((CARD_HEIGHT, CARD_WIDTH, 3), 128, np.uint8)
        self.assertIs(plain, tighten(plain))
        white_bordered = np.full((CARD_HEIGHT, CARD_WIDTH, 3), 235, np.uint8)
        white_bordered[30:-30, 25:-25] = card_image(2)[30:-30, 25:-25]
        cv2.rectangle(white_bordered, (25, 30), (CARD_WIDTH - 26, CARD_HEIGHT - 31), (20, 20, 20), 3)
        self.assertIs(white_bordered, tighten(white_bordered))

    def test_the_surroundings_widen_the_corners_box_within_the_frame(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        self.assertEqual((561, 281), surrounding(frame, [(100, 100), (300, 100), (300, 500), (100, 500)]).shape[:2])
        self.assertEqual((601, 301), surrounding(frame, [(0, 0), (250, 0), (250, 500), (0, 500)]).shape[:2])
        self.assertIsNone(surrounding(frame, [(5, 5), (5, 5), (5, 5), (5, 5)]))

    def test_guide_crop_fits_landscape_and_portrait_frames(self):
        for shape in ((720, 1280, 3), (1280, 720, 3)):
            frame = np.zeros(shape, np.uint8)
            frame[shape[0] // 2 - 100:shape[0] // 2 + 100, shape[1] // 2 - 70:shape[1] // 2 + 70] = 255
            crop = guide_crop(frame)
            self.assertEqual((CARD_HEIGHT, CARD_WIDTH, 3), crop.shape, shape)
            self.assertGreater(crop[CARD_HEIGHT // 2, CARD_WIDTH // 2].mean(), 200, shape)
            self.assertLess(crop[5, 5].mean(), 50, shape)

    def test_decode_refuses_empty_broken_and_oversized_images(self):
        self.assertIsNone(decode_image(b""))
        self.assertIsNone(decode_image(b"garbage"))
        buffer = io.BytesIO()
        Image.new("L", (5000, 10)).save(buffer, format="PNG")
        self.assertIsNone(decode_image(buffer.getvalue()))
        self.assertIsNotNone(decode_image(cv2.imencode(".png", card_image(1))[1].tobytes()))

    def test_nothing_card_shaped_gives_none(self):
        self.assertIsNone(find_card(np.full((720, 1280, 3), 128, np.uint8)))
        square = np.full((720, 1280, 3), 200, np.uint8)
        cv2.rectangle(square, (400, 100), (900, 600), (20, 20, 20), -1)
        self.assertIsNone(find_card(square))


class IndexedCase(DatabaseTestCase):
    """Card data from the fake Scryfall with an index built by the fake embedder on generated card images."""

    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        self.embedder = FakeEmbedder()
        self.fetched = []

    def fetch(self, _client, url: str):
        self.fetched.append(url)
        set_code = next(code for code, image in IMAGES.items() if url == small_image_url(image))
        return card_image(IMAGE_SEEDS[set_code])

    def build(self):
        return build_index(SessionFactory, None, self.embedder, fetch=self.fetch)


class IndexTest(IndexedCase):
    def test_embeds_every_printing_once_and_continues_after_failures(self):
        self.assertEqual({"embedded": 5, "failed": 0}, self.build())
        self.assertEqual({"embedded": 0, "failed": 0}, self.build())
        with SessionFactory() as session:
            self.assertEqual(0, missing_embeddings(session, "fake-model"))

    def test_a_changed_image_is_embedded_again(self):
        self.build()
        with SessionFactory.begin() as session:
            session.execute(update(Printing).where(Printing.set_code == "lea").values(image_normal=IMAGES["lea"] + "?2"))
        before = dict(IMAGES)
        IMAGES["lea"] = IMAGES["lea"] + "?2"
        try:
            self.assertEqual(1, self.build()["embedded"])
        finally:
            IMAGES.clear()
            IMAGES.update(before)

    def test_a_new_model_embeds_everything_again(self):
        self.build()
        self.embedder = FakeEmbedder("other-model")
        self.assertEqual(5, self.build()["embedded"])

    def test_images_that_fail_to_load_are_counted_and_retried(self):
        self.fetch = lambda _client, url: None
        self.assertEqual({"embedded": 0, "failed": 5}, self.build())
        with SessionFactory() as session:
            self.assertEqual(5, missing_embeddings(session, "fake-model"))

    def test_small_image_url(self):
        self.assertEqual("https://cards.scryfall.io/small/front/a/b/x.jpg?1",
                         small_image_url("https://cards.scryfall.io/normal/front/a/b/x.jpg?1"))

    def test_a_photographed_card_is_recognised(self):
        self.build()
        with SessionFactory() as session:
            result = recognise(session, self.embedder, photographed(card_image(IMAGE_SEEDS["m19"])))
        self.assertIsNotNone(result.corners)
        self.assertEqual(LLANOWAR, result.candidates[0].oracle_id)
        self.assertEqual("m19", result.candidates[0].set_code)
        self.assertEqual(3, len(result.candidates))
        self.assertEqual(len({candidate.oracle_id for candidate in result.candidates}), 3)
        self.assertGreater(result.margin, 0.05)

    def test_an_upside_down_card_is_recognised(self):
        self.build()
        card = cv2.rotate(card_image(IMAGE_SEEDS["isd"]), cv2.ROTATE_180)
        with SessionFactory() as session:
            result = recognise(session, self.embedder, photographed(card))
        self.assertEqual(DELVER, result.candidates[0].oracle_id)

    def test_a_card_crowding_the_neighbours_gets_a_lower_bound_margin(self):
        self.build()
        with SessionFactory() as session:
            candidates, margin = nearest_cards(session, self.embedder.embed([card_image(IMAGE_SEEDS["m19"])])[0],
                                               self.embedder.name)
        self.assertEqual(3, len(candidates))
        self.assertLess(margin, 1.0)

    def test_a_card_on_a_scan_sheet_is_recognised_under_a_colour_cast(self):
        self.build()
        sheet = render_sheet(SINGLE, {0: card_image(IMAGE_SEEDS["isd"])})
        with SessionFactory() as session:
            result = recognise(session, self.embedder, photograph(sheet, tint=(0.75, 0.95, 1.2), brightness=0.7))
            empty = recognise(session, self.embedder, photograph(render_sheet(SINGLE, {})))
        self.assertEqual(DELVER, result.candidates[0].oracle_id)
        self.assertEqual(4, len(result.corners))
        self.assertEqual([], empty.candidates)

    def test_only_embeddings_of_the_current_model_count(self):
        self.build()
        with SessionFactory() as session:
            result = recognise(session, FakeEmbedder("other-model"), photographed(card_image(3)))
        self.assertEqual([], result.candidates)


class EvaluationTest(IndexedCase):
    def test_counts_hits_misses_and_unknown_names(self):
        self.build()
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            cv2.imwrite(str(folder / "Llanowar Elves.jpg"), photographed(card_image(IMAGE_SEEDS["m19"])))
            cv2.imwrite(str(folder / "Delver of Secrets (2).jpg"), photographed(card_image(IMAGE_SEEDS["isd"])))
            cv2.imwrite(str(folder / "Sol Ring.png"), photographed(card_image(IMAGE_SEEDS["m19"])))
            cv2.imwrite(str(folder / "Black Lotus.jpg"), card_image(9))
            (folder / "notes.txt").write_text("ignored")
            with SessionFactory() as session:
                evaluation = evaluate(session, self.embedder, folder)
        self.assertEqual(4, evaluation.photos)
        self.assertEqual(["Black Lotus.jpg"], evaluation.unknown_labels)
        self.assertEqual((2, 3), (evaluation.top1, len(evaluation.margins)))
        self.assertEqual([("Sol Ring.png", "Llanowar Elves")], evaluation.misses)
        self.assertIn("Top 1: 66.7%", report(evaluation))

    def test_reading_the_name_line_can_be_measured(self):
        self.build()
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            cv2.imwrite(str(folder / "Sol Ring.png"), photographed(card_image(IMAGE_SEEDS["m19"])))
            with SessionFactory() as session:
                evaluation = evaluate(session, self.embedder, folder, NameCheck(FakeReader("Sol Ring"), 2.0, 0.75))
        self.assertEqual(1, evaluation.top1)
        self.assertIn("name line read: yes", report(evaluation))


class CaptureEvaluationTest(IndexedCase):
    def keep(self, root: Path, user_id: int, outcome: str, oracle_id: str, image, around=None) -> None:
        capture_id = str(uuid.uuid4())
        if image is not None:
            cv2.imwrite(str(root / f"{capture_id}.jpg"), image)
        if around is not None:
            cv2.imwrite(str(root / f"{capture_id}-surround.jpg"), around)
        with SessionFactory.begin() as session:
            session.add(ScanCapture(id=capture_id, user_id=user_id, captured_at=datetime.now(UTC), path=f"{capture_id}.jpg",
                                    surround_path=f"{capture_id}-surround.jpg" if around is not None else None,
                                    outcome=outcome, oracle_id=oracle_id, candidates=[], model="fake-model"))

    def test_cutting_out_is_measured_again_on_the_kept_surroundings(self):
        self.build()
        alice = make_user("alice")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.keep(root, alice, "counted", LLANOWAR, card_image(IMAGE_SEEDS["m19"]),
                      photographed(card_image(IMAGE_SEEDS["m19"])))
            self.keep(root, alice, "picked", DELVER, card_image(IMAGE_SEEDS["isd"]))
            with SessionFactory() as session:
                evaluation = evaluate_captures(session, root, self.embedder, None, 0.05, 0.75, 0.9, surround=True)
        self.assertEqual(1, evaluation.captures)
        self.assertEqual((1, 1), (evaluation.groups["all"].image.tried, evaluation.groups["all"].image.hits))
        self.assertIn("cut out again from the surroundings: yes", report_captures(evaluation))

    def test_scores_image_and_name_per_outcome_on_kept_images(self):
        self.build()
        alice = make_user("alice")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.keep(root, alice, "counted", LLANOWAR, card_image(IMAGE_SEEDS["m19"]))
            self.keep(root, alice, "picked", DELVER, card_image(IMAGE_SEEDS["isd"]))
            self.keep(root, alice, "picked", LLANOWAR, card_image(IMAGE_SEEDS["isd"]))
            self.keep(root, alice, "picked", DELVER, None)
            self.keep(root, alice, "dismissed", LLANOWAR, card_image(IMAGE_SEEDS["m19"]))
            with SessionFactory() as session:
                plain = evaluate_captures(session, root, self.embedder, None, 0.05, 0.75, 0.9)
                read = evaluate_captures(session, root, self.embedder, FakeReader("Llanowar Elves"), 0.05, 0.75, 0.9)
                other = evaluate_captures(session, root, self.embedder, None, 0.05, 0.75, 0.9, user_id=alice + 1)
        self.assertEqual((4, 1), (plain.captures, plain.unreadable))
        everything, picked = plain.groups["all"], plain.groups["picked"]
        self.assertEqual((3, 2), (everything.image.tried, everything.image.hits))
        self.assertEqual((2, 1), (picked.image.tried, picked.image.hits))
        self.assertEqual(0, everything.name_read.tried)
        self.assertNotIn("name read", report_captures(plain))
        self.assertEqual((3, 2), (read.groups["all"].name_read.tried, read.groups["all"].name_read.hits))
        self.assertEqual(2, read.groups["all"].name_found.hits)
        self.assertEqual([("picked", "Llanowar Elves", "Delver of Secrets // Insectile Aberration")], read.misreads)
        self.assertEqual(1, read.groups["picked"].combined.hits)
        self.assertIn("name alone finds the card", report_captures(read))
        self.assertIn("Misread names (1", report_captures(read))
        self.assertEqual(0, other.captures)


class RecognitionApiTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        main.app.state.embedder = FakeEmbedder()
        index_fixture_printings(main.app.state.embedder)
        make_user("alice")

    def jpeg(self, image) -> bytes:
        return cv2.imencode(".jpg", image)[1].tobytes()

    def test_recognises_an_uploaded_frame(self):
        with signed_in("alice") as client:
            response = client.post("/api/recognition", content=self.jpeg(photographed(card_image(4))),
                                   headers={"Content-Type": "image/jpeg"})
        self.assertEqual(200, response.status_code, response.text)
        body = response.json()
        self.assertEqual(DELVER, body["candidates"][0]["oracle_id"])
        self.assertTrue(body["certain"])
        self.assertEqual(4, len(body["corners"]))

    def test_refuses_anonymous_garbage_and_oversized_bodies(self):
        with app_client() as anonymous:
            self.assertEqual(401, anonymous.post("/api/recognition", content=b"x").status_code)
        with signed_in("alice") as client:
            self.assertEqual("recognition.unreadable", client.post("/api/recognition", content=b"no image").json()["detail"])
            self.assertEqual("recognition.unreadable", client.post("/api/recognition", content=b"").json()["detail"])
            self.assertEqual(413, client.post("/api/recognition", content=b"0" * 3_000_001).status_code)
            del client.headers["X-Requested-With"]
            self.assertEqual(403, client.post("/api/recognition", content=self.jpeg(card_image(1))).status_code)
