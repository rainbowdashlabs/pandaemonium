import tempfile
import unittest
from pathlib import Path

import numpy as np

from db.engine import SessionFactory
from recognition.collector import (DETAIL_SCALE, collector_text, detail_image, find_printing, parse_collector,
                                   set_codes)
from recognition.detection import CARD_HEIGHT, CARD_WIDTH
from recognition.ocr import NameCheck
from recognition.search import Recognition
from services.card_data import sync_cards
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import GERMAN_ELVES, LLANOWAR, SOL_RING, FakeScryfall
from tests.test_name_match import ELVES_EN, IMAGE, RING, FakeReader

SETS = {"xln", "ogw", "lci", "m19", "j22", "c21"}
CORNERS = [(100.0, 50.0), (400.0, 50.0), (400.0, 470.0), (100.0, 470.0)]
FRAME = np.zeros((720, 1280, 3), np.uint8)


class ParseCollectorTest(unittest.TestCase):
    def test_reads_old_and_new_collector_lines(self):
        self.assertEqual(("xln", "138", "de"), parse_collector(["138/279 U", "XLNDEZACK STELLA"], SETS))
        self.assertEqual(("lci", "159", "en"), parse_collector(["C 0159", "LCIENLARS GRANT-WEST"], SETS))
        self.assertEqual(("ogw", "47", "de"), parse_collector(["Frontalangriff", "047/184 C", "OGW·DE RAYMOND"], SETS))
        self.assertEqual(("j22", "98", "de"), parse_collector(["098", "J22:DE JOHN AVON"], SETS))

    def test_the_number_comes_from_the_line_nearest_the_set_line(self):
        self.assertEqual(("j22", "118", "de"), parse_collector(["Gewinne 3 Leben", "118", "J22 DE IRINA"], SETS))

    def test_nothing_without_a_known_set_or_a_number(self):
        self.assertIsNone(parse_collector(["236/249", "Wizards of the Coast"], SETS))
        self.assertIsNone(parse_collector(["XLN DE ZACK"], SETS))
        self.assertIsNone(parse_collector([], SETS))


class CollectorTextTest(unittest.TestCase):
    def test_shows_set_number_and_language(self):
        self.assertEqual("VOW · 252 · EN", collector_text(("vow", "252", "en")))
        self.assertEqual("J22 · 98", collector_text(("j22", "98", None)))


class DetailImageTest(unittest.TestCase):
    def test_cuts_the_card_out_at_detail_size_and_the_way_it_was_searched(self):
        frame = FRAME.copy()
        frame[50:60, 100:400] = 255
        upright = detail_image(frame, CORNERS, turned=False)
        turned = detail_image(frame, CORNERS, turned=True)
        self.assertEqual((CARD_HEIGHT * DETAIL_SCALE, CARD_WIDTH * DETAIL_SCALE, 3), upright.shape)
        self.assertGreater(upright[:30].mean(), turned[:30].mean())
        self.assertGreater(turned[-30:].mean(), upright[-30:].mean())

    def test_a_card_too_small_in_the_frame_has_no_detail(self):
        self.assertIsNone(detail_image(FRAME, [(0.0, 0.0), (100.0, 0.0), (100.0, 140.0), (0.0, 140.0)], turned=False))


class CollectorCheckTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])

    def refine(self, lines: tuple[str, ...], recognition: Recognition, text: str = ""):
        reader = FakeReader(text, lines)
        check = NameCheck(reader, min_margin=0.05, min_similarity=0.75)
        return check.refine(self.session, recognition, IMAGE, FRAME, False), reader

    def test_finds_the_printing_of_a_set_code_and_number(self):
        self.assertIn("m19", set_codes(self.session))
        printing = find_printing(self.session, ("m19", "314", "de"))
        self.assertEqual((LLANOWAR, GERMAN_ELVES), (printing.oracle_id, printing.scryfall_id))
        self.assertIsNone(find_printing(self.session, ("m19", "999", None)))

    def test_a_collector_line_of_a_candidate_decides_its_exact_printing(self):
        result, _ = self.refine(("314/280 C", "M19 DE ARTIST"), Recognition(CORNERS, [RING, ELVES_EN], 0.01))
        best = result.candidates[0]
        self.assertEqual((LLANOWAR, GERMAN_ELVES, "de"), (best.oracle_id, best.printing_id, best.lang))
        self.assertTrue(result.printing_read)
        self.assertEqual(0.05, result.margin)
        self.assertEqual("M19 · 314 · DE", result.read_collector)

    def test_a_collector_line_no_other_evidence_supports_is_only_shown(self):
        result, _ = self.refine(("314/280 C", "M19 DE ARTIST"), Recognition(CORNERS, [RING], 0.01))
        self.assertEqual((SOL_RING, False), (result.candidates[0].oracle_id, result.printing_read))
        self.assertEqual("M19 · 314 · DE", result.read_collector)

    def test_a_line_without_a_known_set_is_shown_as_read(self):
        result, _ = self.refine(("236/249", "Wizards of the Coast"), Recognition(CORNERS, [RING, ELVES_EN], 0.01))
        self.assertEqual(("236/249 / Wizards of the Coast", False), (result.read_collector, result.printing_read))

    def test_without_a_frame_or_corners_the_collector_line_is_not_read(self):
        reader = FakeReader("", ("314/280 C", "M19 DE ARTIST"))
        check = NameCheck(reader, min_margin=0.05, min_similarity=0.75)
        check.refine(self.session, Recognition(CORNERS, [RING, ELVES_EN], 0.01), IMAGE)
        check.refine(self.session, Recognition(None, [RING, ELVES_EN], 0.01), IMAGE, FRAME, False)
        self.assertEqual(0, reader.line_reads)
