import unittest

import cv2
import numpy as np

from recognition.setup import assess
from recognition.templates import GRID, SINGLE
from tests.sheet_fixtures import photograph, photograph_at_angle, render_sheet


def statuses(setup) -> dict[str, str]:
    return {check.code: check.status for check in setup.checks}


def params(setup, code: str) -> dict:
    return next(check.params for check in setup.checks if check.code == code)


def well_placed(sheet: np.ndarray, **options) -> np.ndarray:
    return photograph(sheet, size=(1600, 900), tilt=0.03, **options)


class SetupTest(unittest.TestCase):
    def test_a_well_placed_sheet_is_ready(self):
        setup = assess(well_placed(render_sheet(GRID, {})))
        self.assertTrue(setup.ready, setup.checks)
        self.assertEqual(6, len(setup.slots))

    def test_no_sheet(self):
        setup = assess(np.full((720, 1280, 3), 100, np.uint8))
        self.assertEqual({"setup.sheet": "bad"}, statuses(setup))
        self.assertFalse(setup.ready)

    def test_a_covered_marker_warns(self):
        sheet = render_sheet(GRID, {})
        rect = GRID.markers[4].rect
        sheet[int(rect.y * 4):int((rect.y + rect.height) * 4), int(rect.x * 4):int((rect.x + rect.width) * 4)] = 235
        setup = assess(well_placed(sheet))
        self.assertEqual("warn", statuses(setup)["setup.sheet"])
        self.assertEqual({"found": 5, "total": 6}, params(setup, "setup.sheet"))

    def test_too_far_and_blurred(self):
        far = assess(photograph(render_sheet(SINGLE, {}), size=(800, 450), tilt=0.03))
        self.assertEqual("bad", statuses(far)["setup.distance"])
        blurred = assess(well_placed(render_sheet(GRID, {}), blur=13))
        self.assertNotEqual("ok", statuses(blurred)["setup.sharpness"])
        dim = assess(well_placed(render_sheet(GRID, {}), brightness=0.65))
        self.assertEqual("ok", statuses(dim)["setup.sharpness"])

    def test_the_viewing_angle_is_estimated_in_degrees(self):
        sheet = render_sheet(GRID, {})
        for degrees, status in ((10, "ok"), (32, "warn"), (48, "bad")):
            setup = assess(photograph_at_angle(sheet, degrees))
            estimate = params(setup, "setup.tilt")["degrees"]
            self.assertLess(abs(estimate - degrees), 5, (degrees, estimate))
            self.assertEqual(status, statuses(setup)["setup.tilt"], degrees)

    def test_light_levels(self):
        sheet = render_sheet(GRID, {})
        self.assertEqual("bad", statuses(assess(well_placed(sheet, brightness=0.4)))["setup.dark"])
        self.assertEqual("warn", statuses(assess(well_placed(sheet, brightness=0.6)))["setup.dark"])
        self.assertEqual("warn", statuses(assess(well_placed(sheet, brightness=1.06)))["setup.bright"])
        cast = assess(well_placed(sheet, tint=(0.7, 0.9, 1.05)))
        self.assertEqual("info", statuses(cast)["setup.cast"])

    def test_glare_on_a_slot(self):
        sheet = render_sheet(GRID, {})
        self.assertEqual("ok", statuses(assess(well_placed(sheet)))["setup.glare"])
        slot = GRID.slots[1]
        centre = (round((slot.x + slot.width / 2) * 4), round((slot.y + slot.height / 2) * 4))
        small, large = sheet.copy(), sheet.copy()
        cv2.circle(small, centre, 40, (255, 255, 255), -1)
        cv2.circle(large, centre, 110, (255, 255, 255), -1)
        self.assertEqual("warn", statuses(assess(well_placed(small)))["setup.glare"])
        self.assertEqual("bad", statuses(assess(well_placed(large)))["setup.glare"])

    def test_covered_patches_warn_instead_of_judging_the_light(self):
        sheet = render_sheet(GRID, {})
        for patch in (GRID.white, GRID.grey, GRID.black):
            sheet[int(patch.y * 4) - 4:int((patch.y + patch.height) * 4) + 4,
                  int(patch.x * 4) - 4:int((patch.x + patch.width) * 4) + 4] = (90, 120, 170)
        found = statuses(assess(well_placed(sheet)))
        self.assertEqual("warn", found["setup.patches"])
        self.assertFalse({"setup.brightness", "setup.dark", "setup.bright", "setup.cast"} & found.keys())
