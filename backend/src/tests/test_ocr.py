import tempfile
import unittest
from pathlib import Path
from difflib import SequenceMatcher

import cv2
import numpy as np

from recognition.ocr import LINE_HEIGHT, NameReader, name_line
from recognition.sheet import find_sheet
from recognition.templates import GRID, SINGLE
from tests.recognition_fixtures import named_card
from tests.sheet_fixtures import photograph, render_sheet

READER = NameReader(Path(tempfile.gettempdir()) / "pandaemonium-test-models" / "rapidocr")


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

    def test_reads_names_through_the_camera_on_both_sheets(self):
        for name, template, size in (("Elfen von Llanowar", SINGLE, (1600, 900)), ("Delver of Secrets", GRID, (1600, 900)),
                                     ("Sol Ring", SINGLE, (1280, 720))):
            read = read_through_camera(name, template, size)
            self.assertGreater(SequenceMatcher(None, name.lower(), read.lower()).ratio(), 0.85, (template.name, size, read))

    def test_a_blurred_far_away_name_is_read_at_least_in_part(self):
        text = read_through_camera("Llanowar Elves", GRID, (1280, 720), blur=3)
        self.assertTrue(text, "nothing read")
