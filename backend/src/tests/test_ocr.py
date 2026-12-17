import tempfile
import unittest
from unittest import mock
from pathlib import Path

import cv2
import numpy as np

from recognition.ocr import LINE_HEIGHT, NameReader, ReadName, name_line, name_similarity
from recognition.sheet import find_sheet
from recognition.templates import GRID, SINGLE
from tests.recognition_fixtures import named_card
from tests.sheet_fixtures import photograph, render_sheet
from web.settings import settings

READER = NameReader(Path(tempfile.gettempdir()) / "pandaemonium-test-models" / "rapidocr")


def setUpModule():
    if not READER.load():
        raise RuntimeError("the OCR model could not be loaded")


def read_through_camera(name: str, template, size: tuple[int, int], blur: int = 0) -> str:
    """The name OCR reads from a card with that name lying in the first slot of a photographed sheet."""
    frame = photograph(render_sheet(template, {0: named_card(name)}), size=size, tilt=0.03, blur=blur)
    rng = np.random.default_rng(4)
    noisy = np.clip(frame.astype(np.float32) + rng.normal(0, 5, frame.shape), 0, 255).astype(np.uint8)
    decoded = cv2.imdecode(cv2.imencode(".jpg", noisy, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], cv2.IMREAD_COLOR)
    return READER.read(find_sheet(decoded).slots[0].image).text


class NameLineTest(unittest.TestCase):
    def test_the_name_line_is_cut_and_scaled(self):
        line = name_line(named_card("Sol Ring"))
        self.assertEqual(LINE_HEIGHT, line.shape[0])
        self.assertGreater(line.shape[1], line.shape[0] * 5)

    def test_reads_a_clear_name(self):
        self.assertEqual("Llanowar Elves", READER.read(named_card("Llanowar Elves")).text)

    def test_reads_umlauts_and_compares_them_folded(self):
        self.assertEqual("Höhlenstampfer", READER.read(named_card("Höhlenstampfer")).text)
        self.assertEqual(1.0, name_similarity("Gehartete Veteranin", "Gehärtete Veteranin"))
        self.assertEqual(1.0, name_similarity("Strasse", "Straße"))

    def test_finds_the_name_in_a_crop_that_is_off(self):
        card = named_card("Llanowar Elves")
        shifted = cv2.copyMakeBorder(card, 40, 0, 0, 0, cv2.BORDER_CONSTANT, value=(200, 120, 30))[:card.shape[0]]
        self.assertEqual("Llanowar Elves", READER.read(shifted).text)

    def test_reads_names_through_the_camera_on_both_sheets(self):
        for name, template, size in (("Elfen von Llanowar", SINGLE, (1600, 900)), ("Delver of Secrets", GRID, (1600, 900)),
                                     ("Sol Ring", SINGLE, (1280, 720))):
            read = read_through_camera(name, template, size)
            self.assertGreaterEqual(name_similarity(read, name), settings.ocr_min_similarity, (template.name, size, read))

    def test_a_blurred_far_away_name_is_read_at_least_in_part(self):
        text = read_through_camera("Llanowar Elves", GRID, (1280, 720), blur=3)
        self.assertTrue(text, "nothing read")


class FailingLoadTest(unittest.TestCase):
    def test_a_reader_whose_model_cannot_load_reads_nothing(self):
        reader = NameReader(Path(tempfile.gettempdir()) / "pandaemonium-test-models" / "unreachable")
        with mock.patch("rapidocr.RapidOCR", side_effect=OSError("offline")):
            self.assertFalse(reader.load())
            self.assertEqual(ReadName("", 0.0), reader.read(named_card("Sol Ring")))

    def test_a_failing_read_reads_nothing(self):
        broken = mock.Mock(side_effect=RuntimeError("bad input"))
        with mock.patch.object(READER, "_engine", broken):
            self.assertEqual(ReadName("", 0.0), READER.read(named_card("Sol Ring")))

    def test_a_reader_not_loaded_yet_reads_nothing_and_starts_loading(self):
        reader = NameReader(Path(tempfile.gettempdir()) / "pandaemonium-test-models" / "later")
        with mock.patch.object(reader, "start") as start:
            self.assertEqual("", reader.read(named_card("Sol Ring")).text)
        start.assert_called_once()
