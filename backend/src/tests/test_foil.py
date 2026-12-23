import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np

from db.captures import ScanCapture
from db.cards import Printing
from db.collection import CollectionEntry
from db.engine import SessionFactory
from recognition.foil import GlossReading, collector_marker, decide_foil, foil_from_finishes, read_gloss
from recognition.templates import FEEDER
from services.captures import delete_captures
from services.card_data import sync_cards
from services.foil_check import check_foil
from services.sorting import SortedCard
from tests.auth_client import make_user
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import LLANOWAR, FakeScryfall
from tests.sheet_fixtures import photograph, render_sheet

ELVES_EN = "66666666-6666-6666-6666-666666666666"
CAPTURE = "11111111-1111-1111-1111-111111111111"
SETS = {"m19", "xln", "vow", "lci", "mkm", "j22"}


def card(width: int = 200, height: int = 280) -> np.ndarray:
    return np.full((height, width, 3), 90, np.uint8)


def with_spot(image: np.ndarray, kind: str) -> np.ndarray:
    """The card with a bright gloss spot: a band of changing saturated hues, plain white, or clipped to full white."""
    lit = image.copy()
    height, width = image.shape[:2]
    top, bottom, left, right = height * 3 // 8, height * 5 // 8, width * 3 // 10, width * 7 // 10
    for column in range(left, right):
        if kind == "rainbow":
            hue = np.uint8([[[(column - left) * 180 // (right - left) % 180, 220, 230]]])
            colour = cv2.cvtColor(hue, cv2.COLOR_HSV2BGR)[0, 0]
        elif kind == "white":
            colour = (240, 240, 240)
        else:
            colour = (255, 255, 255)
        lit[top:bottom, column] = colour
    return lit


def encoded(frame: np.ndarray) -> bytes:
    return cv2.imencode(".png", frame)[1].tobytes()


def field_frames(spot: str, size: tuple[int, int] = (1280, 720)) -> tuple[bytes, bytes]:
    """The feeder deck photographed with a card in its field, once plain and once with a gloss spot on the card."""
    plain_card = np.full((680, 488, 3), 90, np.uint8)
    frames = [photograph(render_sheet(FEEDER, {0: image}), size=size, tilt=0.03)
              for image in (plain_card, with_spot(plain_card, spot))]
    return encoded(frames[0]), encoded(frames[1])


class GlossTest(unittest.TestCase):
    def test_a_rainbow_spot_reads_as_foil_and_a_white_one_as_plain(self):
        plain = card()
        self.assertTrue(read_gloss(plain, with_spot(plain, "rainbow")).foil)
        self.assertFalse(read_gloss(plain, with_spot(plain, "white")).foil)

    def test_no_spot_and_a_clipped_spot_are_no_answer(self):
        plain = card()
        self.assertIsNone(read_gloss(plain, plain.copy()).foil)
        self.assertIsNone(read_gloss(plain, with_spot(plain, "clipped")).foil)

    def test_a_middling_spot_is_no_answer(self):
        self.assertIsNone(GlossReading(lit_share=0.05, clipped_share=0.2, coloured_share=0.15, hue_spread=0.25).foil)


class CollectorMarkerTest(unittest.TestCase):
    def test_star_and_dot_between_a_known_set_code_and_a_language(self):
        self.assertTrue(collector_marker(["0252/277 R", "VOW ★ EN"], SETS))
        self.assertTrue(collector_marker(["LCI * DE"], SETS))
        self.assertFalse(collector_marker(["138/279 U", "XLN • EN"], SETS))
        self.assertFalse(collector_marker(["mkm · en"], SETS))

    def test_rules_text_and_mangled_reads_are_no_mark(self):
        for lines in (["Draw a card. If you do"], ["Frontalangriff"], ["XLNDEZACK"], ["J22:DE"], ["OGW·DE"],
                      ["TM & © 2024 Wizards"], ["XLN • ENTER"]):
            self.assertIsNone(collector_marker(lines, SETS), lines)


class DecisionTest(unittest.TestCase):
    def test_finishes_decide_first_then_the_collector_line_then_the_gloss(self):
        foil_spot = GlossReading(0.05, 0.1, 0.6, 0.6)
        self.assertEqual((True, "finishes"), tuple(vars(decide_foil(["foil"], False, None)).values()))
        self.assertEqual((False, "finishes"), tuple(vars(decide_foil(["nonfoil"], True, foil_spot)).values()))
        self.assertEqual((False, "collector"), tuple(vars(decide_foil(["nonfoil", "foil"], False, foil_spot)).values()))
        self.assertEqual((True, "gloss"), tuple(vars(decide_foil(["nonfoil", "foil"], None, foil_spot)).values()))
        self.assertEqual((None, None), tuple(vars(decide_foil(None, None, None)).values()))

    def test_one_finish_settles_the_question(self):
        self.assertTrue(foil_from_finishes(["foil", "etched"]))
        self.assertFalse(foil_from_finishes(["nonfoil"]))
        self.assertIsNone(foil_from_finishes(["nonfoil", "foil"]))
        self.assertIsNone(foil_from_finishes([]))


class FakeReader:
    def __init__(self, lines: list[str]):
        self.lines = lines

    def read_lines(self, image) -> list[str]:
        return self.lines


class FoilCheckTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        self.alice = make_user("alice")
        with SessionFactory.begin() as session:
            entry = CollectionEntry(user_id=self.alice, oracle_id=LLANOWAR, location_id=None, printing_id=ELVES_EN, foil=False,
                                    quantity=1)
            session.add(entry)
            session.flush()
            self.entry = entry.id
            session.add(ScanCapture(id=CAPTURE, user_id=self.alice, captured_at=datetime.now(UTC),
                                    path=f"{self.alice}/2026-12/{CAPTURE}.jpg", outcome="counted", model="test", candidates=[],
                                    entry_id=self.entry))
        self.root = Path(self._data.name)
        (self.root / str(self.alice) / "2026-12").mkdir(parents=True)

    def finishes(self, finishes: list[str]) -> None:
        with SessionFactory.begin() as session:
            session.get(Printing, ELVES_EN).finishes = finishes

    def counted(self, **changes) -> SortedCard:
        return SortedCard(**({"review": False, "card": {"oracle_id": LLANOWAR}, "entry_id": self.entry,
                              "printing_id": ELVES_EN, "capture_id": CAPTURE} | changes))

    def check(self, card: SortedCard, plain=None, glossed=None, reader=None):
        with SessionFactory.begin() as session:
            return check_foil(session, self.alice, card, plain, glossed, reader, self.root)

    def capture(self) -> ScanCapture:
        with SessionFactory() as session:
            return session.get(ScanCapture, CAPTURE)

    def entries(self) -> list[tuple[bool, int]]:
        with SessionFactory() as session:
            return [(entry.foil, entry.quantity) for entry in session.query(CollectionEntry).all()]

    def test_a_foil_only_printing_rebooks_the_copy_and_relinks_the_capture_without_any_picture(self):
        self.finishes(["foil"])
        booked, verdict = self.check(self.counted())
        self.assertEqual((True, "finishes", True), (verdict.foil, verdict.source, booked.foil))
        self.assertEqual([(True, 1)], self.entries())
        capture = self.capture()
        self.assertEqual((True, "finishes", booked.entry_id), (capture.foil, capture.foil_source, capture.entry_id))

    def test_the_gloss_light_on_the_feeder_deck_finds_a_foil_and_keeps_its_image(self):
        self.finishes(["nonfoil", "foil"])
        booked, verdict = self.check(self.counted(), *field_frames("rainbow"))
        self.assertEqual((True, "gloss", True), (verdict.foil, verdict.source, booked.foil))
        self.assertEqual([(True, 1)], self.entries())
        capture = self.capture()
        self.assertTrue((self.root / capture.gloss_path).is_file())
        self.assertEqual("gloss", capture.foil_source)
        with SessionFactory.begin() as session:
            delete_captures(session, self.root, [session.get(ScanCapture, CAPTURE)])
        self.assertFalse((self.root / capture.gloss_path).exists())

    def test_a_white_gloss_spot_keeps_a_plain_card_plain(self):
        self.finishes(["nonfoil", "foil"])
        _, verdict = self.check(self.counted(), *field_frames("white"))
        self.assertEqual((False, "gloss"), (verdict.foil, verdict.source))
        self.assertEqual([(False, 1)], self.entries())

    def test_the_collector_line_from_the_scan_or_read_now_decides_before_the_gloss(self):
        self.finishes(["nonfoil", "foil"])
        _, verdict = self.check(self.counted(collector_lines=("314/280 C", "M19 • EN")), *field_frames("rainbow"))
        self.assertEqual((False, "collector"), (verdict.foil, verdict.source))
        _, verdict = self.check(self.counted(), *field_frames("white", (2560, 1440)), reader=FakeReader(["314/280 C", "M19 ★ EN"]))
        self.assertEqual((True, "collector"), (verdict.foil, verdict.source))
        self.assertEqual([(True, 1)], self.entries())

    def test_without_pictures_an_open_finish_stays_as_booked_and_the_capture_says_unsure(self):
        self.finishes(["nonfoil", "foil"])
        booked, verdict = self.check(self.counted())
        self.assertEqual((None, False), (verdict.foil, booked.foil))
        self.assertEqual("unsure", self.capture().foil_source)

    def test_a_card_booked_into_a_deck_or_ticked_keeps_its_booking(self):
        self.finishes(["foil"])
        for counted in (self.counted(deck_id=1), self.counted(entry_id=None, ticked_check_id=1)):
            booked, _ = self.check(counted)
            self.assertTrue(booked.foil)
        self.assertEqual([(False, 1)], self.entries())
