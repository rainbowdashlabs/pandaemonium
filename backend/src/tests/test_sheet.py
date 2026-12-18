import unittest

import cv2
import numpy as np

from recognition.scan import STEADY_DIFFERENCE, fingerprint
from recognition.sheet import Balance, find_sheet, is_empty
from recognition.templates import FEEDER, GRID, SINGLE
from tests.recognition_fixtures import card_image
from tests.sheet_fixtures import photograph, render_sheet


def difference(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.mean(cv2.absdiff(a, b)))


class SheetDetectionTest(unittest.TestCase):
    def test_finds_the_single_sheet_and_straightens_its_card(self):
        card = card_image(1)
        found = find_sheet(photograph(render_sheet(SINGLE, {0: card})))
        self.assertIsNotNone(found)
        self.assertEqual(("single", 4), (found.template.name, found.markers))
        self.assertTrue(found.slots[0].occupied)
        self.assertLess(difference(found.slots[0].image[30:-30, 30:-30], card[30:-30, 30:-30]), 25)

    def test_finds_the_card_feeder_deck_by_its_own_markers(self):
        found = find_sheet(photograph(render_sheet(FEEDER, {0: card_image(1)})))
        self.assertEqual(("feeder", 4, True), (found.template.name, found.markers, found.slots[0].occupied))
        self.assertTrue(found.balance.plausible)

    def test_grid_slots_with_and_without_cards(self):
        cards = {0: card_image(1), 4: card_image(2)}
        found = find_sheet(photograph(render_sheet(GRID, cards)))
        self.assertEqual("grid", found.template.name)
        self.assertEqual([True, False, False, False, True, False], [slot.occupied for slot in found.slots])

    def test_white_balance_removes_a_colour_cast_and_dim_light(self):
        card = card_image(3)
        plain = find_sheet(photograph(render_sheet(SINGLE, {0: card})))
        cast = find_sheet(photograph(render_sheet(SINGLE, {0: card}), tint=(0.7, 0.9, 1.2), brightness=0.6))
        self.assertGreater(cast.balance.cast, 0.3)
        self.assertLess(difference(cast.slots[0].image, plain.slots[0].image), 12)

    def test_uneven_light_leaves_empty_slots_empty_and_light_cards_occupied(self):
        light_card = np.full((680, 488, 3), 240, np.uint8)
        cv2.putText(light_card, "Plains", (60, 340), cv2.FONT_HERSHEY_SIMPLEX, 3, (90, 90, 90), 6)
        found = find_sheet(photograph(render_sheet(GRID, {5: light_card}), falloff=0.3))
        self.assertEqual([False, False, False, False, False, True], [slot.occupied for slot in found.slots])

    def test_a_hand_over_the_patches_leaves_the_colours_as_they_are(self):
        sheet = render_sheet(SINGLE, {0: card_image(1)})
        left, right = SINGLE.white, SINGLE.black
        sheet[int(left.y * 4) - 4:int((left.y + left.height) * 4) + 4,
              int(left.x * 4) - 4:int((right.x + right.width) * 4) + 4] = (90, 120, 170)
        found = find_sheet(photograph(sheet))
        self.assertFalse(found.balance.plausible)
        self.assertTrue(found.slots[0].occupied)

    def test_three_markers_along_one_edge_are_not_enough(self):
        sheet = render_sheet(GRID, {0: card_image(1)})
        for marker in GRID.markers:
            if marker.rect.x > 100:
                rect = marker.rect
                top, bottom = int(rect.y * 4), int((rect.y + rect.height) * 4)
                sheet[top:bottom, int(rect.x * 4):int((rect.x + rect.width) * 4)] = 250
        self.assertIsNone(find_sheet(photograph(sheet)))

    def test_a_card_lying_still_under_camera_jitter_does_not_read_as_moving(self):
        rng = np.random.default_rng(11)
        sheet = render_sheet(GRID, {0: card_image(1), 3: card_image(2)})
        prints = []
        for _ in range(8):
            frame = photograph(sheet, size=(1600, 900), tilt=0.03 + rng.uniform(-0.004, 0.004))
            frame = np.roll(frame, (int(rng.integers(-2, 3)), int(rng.integers(-2, 3))), axis=(0, 1))
            noisy = np.clip(frame.astype(np.float32) + rng.normal(0, 6, frame.shape), 0, 255).astype(np.uint8)
            decoded = cv2.imdecode(cv2.imencode(".jpg", noisy, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], cv2.IMREAD_COLOR)
            found = find_sheet(decoded)
            prints.append([fingerprint(found.slots[index].image) for index in (0, 3)])
        differences = [float(np.abs(a - b).mean()) for before, after in zip(prints, prints[1:])
                       for a, b in zip(before, after)]
        self.assertLess(max(differences), STEADY_DIFFERENCE / 2, differences)

    def test_sensor_noise_on_an_empty_slot_is_not_a_card(self):
        rng = np.random.default_rng(3)
        paper = np.clip(rng.normal(200, 8, (80, 55, 3)), 0, 255).astype(np.uint8)
        self.assertTrue(is_empty(paper))

    def test_patches_outside_the_frame_disable_the_balance(self):
        balance = Balance(black=np.float32([10, 10, 10]), white=np.float32([240, 240, 240]),
                          grey=np.float32([120, 120, 120]))
        self.assertTrue(balance.plausible)
        outside = Balance(black=balance.black, white=balance.white, grey=balance.grey, in_frame=False)
        self.assertFalse(outside.plausible)
        image = np.full((4, 4, 3), 100, np.uint8)
        self.assertTrue(np.array_equal(image, outside.apply(image)))

    def test_a_covered_marker_is_tolerated_but_two_are_not(self):
        sheet = render_sheet(SINGLE, {0: card_image(1)})
        sheet[46 * 4:66 * 4, 40 * 4:60 * 4] = 250
        self.assertEqual(3, find_sheet(photograph(sheet)).markers)
        sheet[46 * 4:66 * 4, 150 * 4:170 * 4] = 250
        self.assertIsNone(find_sheet(photograph(sheet)))

    def test_no_sheet_without_markers(self):
        self.assertIsNone(find_sheet(np.full((720, 1280, 3), 120, np.uint8)))

    def test_slight_blur_still_finds_the_sheet(self):
        self.assertIsNotNone(find_sheet(photograph(render_sheet(GRID, {}), blur=5)))

    def test_bare_paper_is_empty_and_a_card_is_not(self):
        self.assertTrue(is_empty(np.full((680, 488, 3), 245, np.uint8)))
        gradient = np.repeat(np.linspace(170, 240, 488, dtype=np.uint8)[None, :, None], 680, 0).repeat(3, 2)
        self.assertTrue(is_empty(gradient))
        self.assertFalse(is_empty(card_image(1)))
