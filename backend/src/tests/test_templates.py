import json
import unittest
from pathlib import Path

import cv2
import numpy as np

from recognition.templates import (CAP_HEIGHT, FEEDER, GRID, HINT_OFFSET, HINT_SIZE, MARKER_CELLS, MARKER_TEMPLATES,
                                   PRINTABLE, SINGLE, TEMPLATES, TITLE_SIZE, Rect, marker_cells, sheet_geometry)
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase

A4 = (210.0, 297.0)
PRINTER_MARGIN = 5.0
FEEDER_SHEET = Path(__file__).resolve().parents[3] / "hardware" / "card-feeder" / "sheet.json"


def overlaps(a: Rect, b: Rect) -> bool:
    return a.x < b.x + b.width and b.x < a.x + a.width and a.y < b.y + b.height and b.y < a.y + a.height


class TemplateGeometryTest(unittest.TestCase):
    def test_sheets_are_a4_and_everything_lies_inside_the_printable_area(self):
        for template in PRINTABLE:
            self.assertEqual(A4, tuple(sorted((template.width, template.height))))
            parts = [marker.rect for marker in template.markers] + list(template.slots) + [
                template.white, template.grey, template.black, template.scale_bar]
            for part in parts:
                self.assertGreaterEqual(part.x, PRINTER_MARGIN, (template.name, part))
                self.assertGreaterEqual(part.y, PRINTER_MARGIN, (template.name, part))
                self.assertLessEqual(part.x + part.width, template.width - PRINTER_MARGIN, (template.name, part))
                self.assertLessEqual(part.y + part.height, template.height - PRINTER_MARGIN, (template.name, part))

    def test_no_two_parts_overlap(self):
        for template in TEMPLATES.values():
            parts = [marker.rect for marker in template.markers] + list(template.slots) + [
                template.white, template.grey, template.black] + ([template.scale_bar] if template.scale_bar else [])
            for index, part in enumerate(parts):
                for other in parts[index + 1:]:
                    self.assertFalse(overlaps(part, other), (template.name, part, other))

    def test_patches_lie_inside_the_markers_frame(self):
        for template in TEMPLATES.values():
            left = min(marker.rect.x for marker in template.markers)
            top = min(marker.rect.y for marker in template.markers)
            right = max(marker.rect.x + marker.rect.width for marker in template.markers)
            bottom = max(marker.rect.y + marker.rect.height for marker in template.markers)
            for patch in (template.white, template.grey, template.black):
                self.assertTrue(left <= patch.x and patch.x + patch.width <= right and top <= patch.y
                                and patch.y + patch.height <= bottom, (template.name, patch))

    def test_markers_keep_a_quiet_zone_of_two_cells(self):
        def gap(a: Rect, b: Rect) -> float:
            dx = max(b.x - (a.x + a.width), a.x - (b.x + b.width), 0)
            dy = max(b.y - (a.y + a.height), a.y - (b.y + b.height), 0)
            return max(dx, dy)

        for template in TEMPLATES.values():
            parts = list(template.slots) + [template.white, template.grey, template.black] + (
                [template.scale_bar] if template.scale_bar else [])
            for marker in template.markers:
                zone = 2 * marker.rect.width / MARKER_CELLS
                for part in parts + [other.rect for other in template.markers if other is not marker]:
                    self.assertGreaterEqual(gap(marker.rect, part), zone, (template.name, marker.id, part))
                self.assertGreaterEqual(min(marker.rect.x, marker.rect.y, template.width - marker.rect.x - marker.rect.width,
                                            template.height - marker.rect.y - marker.rect.height), zone)

    def test_title_and_hint_stay_inside_the_printable_area_above_the_slots(self):
        for template in PRINTABLE:
            title_top = template.title_at[1] - TITLE_SIZE * CAP_HEIGHT
            hint_bottom = template.title_at[1] + HINT_OFFSET + HINT_SIZE * 0.25
            self.assertGreaterEqual(title_top, PRINTER_MARGIN, template.name)
            top_slot = min(slot.y for slot in template.slots)
            if top_slot < template.title_at[1] + 20:
                self.assertLess(hint_bottom, top_slot - 0.2, template.name)

    def test_slots_are_card_sized_and_marker_ids_name_their_sheet(self):
        self.assertEqual(1, len(SINGLE.slots))
        self.assertEqual(6, len(GRID.slots))
        self.assertTrue(all((slot.width, slot.height) == (63, 88) for template in TEMPLATES.values() for slot in template.slots))
        self.assertEqual({0, 1, 2, 3}, {marker.id for marker in SINGLE.markers})
        self.assertEqual({10, 11, 12, 13, 14, 15}, {marker.id for marker in GRID.markers})
        self.assertEqual({20, 21, 22, 23}, {marker.id for marker in FEEDER.markers})
        self.assertIs(GRID, MARKER_TEMPLATES[14])
        self.assertIs(FEEDER, MARKER_TEMPLATES[22])

    def test_marker_cells_decode_as_their_id(self):
        cells = np.array(marker_cells(13), np.uint8)
        image = np.full((120, 120), 255, np.uint8)
        image[30:90, 30:90] = cv2.resize((1 - cells) * 255, (60, 60), interpolation=cv2.INTER_NEAREST)
        detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50))
        _, ids, _ = detector.detectMarkers(image)
        self.assertEqual([13], ids.ravel().tolist())


class TemplateApiTest(DatabaseTestCase):
    def test_signed_in_users_get_both_printable_sheets(self):
        make_user("alice")
        with signed_in("alice") as client:
            sheets = {sheet["name"]: sheet for sheet in client.get("/api/templates").json()}
        self.assertEqual({"single", "grid"}, set(sheets))
        self.assertEqual(6, len(sheets["grid"]["markers"][0]["cells"]))
        with app_client() as anonymous:
            self.assertEqual(401, anonymous.get("/api/templates").status_code)


class FeederSheetTest(unittest.TestCase):
    def test_the_card_feeder_carries_its_sheet_as_the_app_looks_for_it(self):
        """
        The printed feeder's deck is built from sheet.json, so it has to match the feeder sheet the
        app looks for; `python -m cli feeder-sheet` prints its content anew.
        """
        self.assertEqual(sheet_geometry(FEEDER), json.loads(FEEDER_SHEET.read_text()))
