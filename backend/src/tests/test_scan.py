import unittest

import numpy as np

from recognition.scan import ScanEvent, ScanTracker, SheetScan
from recognition.search import Candidate, Recognition

CORNERS = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]


def seen(card: str | None, margin: float = 0.2, edges: bool = True) -> Recognition:
    """A recognition with `card` on top, leading the next card by `margin`; None for an empty frame."""
    if card is None:
        return Recognition(corners=None, candidates=[], margin=0.0)
    candidates = [Candidate(oracle_id=card, name=card, similarity=0.9, printing_id="p", set_code="s",
                            collector_number="1", image_normal=None),
                  Candidate(oracle_id="other", name="other", similarity=0.9 - margin, printing_id="q",
                            set_code="s", collector_number="2", image_normal=None)]
    return Recognition(corners=CORNERS if edges else None, candidates=candidates, margin=margin)


class ScanTrackerTest(unittest.TestCase):
    def events(self, tracker: ScanTracker, frames: list[Recognition]) -> list[str]:
        return [tracker.observe(frame).event.value for frame in frames]

    def test_a_card_counts_once_after_three_stable_frames(self):
        tracker = ScanTracker(min_margin=0.05)
        self.assertEqual(["none", "none", "accepted", "none", "none"],
                         self.events(tracker, [seen("a")] * 5))

    def test_the_same_card_counts_again_only_after_it_left_the_frame(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("a")] * 3 + [seen(None)] + [seen("a")] * 3 + [seen(None)] * 2 + [seen("a")] * 3
        self.assertEqual(["none", "none", "accepted", "none", "none", "none", "none", "none", "none",
                          "none", "none", "accepted"], self.events(tracker, frames))

    def test_another_card_counts_right_away(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("a")] * 3 + [seen("b")] * 3
        self.assertEqual(["none", "none", "accepted", "none", "none", "accepted"], self.events(tracker, frames))

    def test_a_flicker_restarts_the_streak(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("a"), seen("a"), seen("b"), seen("a"), seen("a"), seen("a")]
        self.assertEqual(["none"] * 5 + ["accepted"], self.events(tracker, frames))

    def test_a_stable_but_uncertain_card_goes_to_review(self):
        tracker = ScanTracker(min_margin=0.05)
        outcome = [tracker.observe(seen("a", margin=0.01)) for _ in range(3)][-1]
        self.assertEqual(ScanEvent.REVIEW, outcome.event)
        self.assertEqual(["a", "other"], [candidate.oracle_id for candidate in outcome.candidates])

    def test_a_review_offers_every_card_that_led_a_frame_since_the_card_came(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("right", margin=0.01), seen("wrong", margin=0.01), seen("right", margin=0.01),
                  seen("third", margin=0.01)] + [seen("wrong", margin=0.01)] * 3
        outcome = [tracker.observe(frame) for frame in frames][-1]
        self.assertEqual(ScanEvent.REVIEW, outcome.event)
        self.assertEqual(["wrong", "other", "right", "third"], [candidate.oracle_id for candidate in outcome.candidates])

    def test_the_card_counted_before_is_no_guess_for_the_next(self):
        tracker = ScanTracker(min_margin=0.05)
        for frame in [seen("a")] * 8:
            tracker.observe(frame)
        tracker.release()
        outcome = [tracker.observe(seen("b", margin=0.01)) for _ in range(3)][-1]
        self.assertEqual(ScanEvent.REVIEW, outcome.event)
        self.assertNotIn("a", [candidate.oracle_id for candidate in outcome.candidates])

    def test_the_guesses_start_afresh_once_the_card_is_gone(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("old", margin=0.01)] + [seen(None)] * 2 + [seen("new", margin=0.01)] * 3
        outcome = [tracker.observe(frame) for frame in frames][-1]
        self.assertEqual(["new", "other"], [candidate.oracle_id for candidate in outcome.candidates])

    def test_one_certain_frame_in_the_streak_is_enough(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("a", margin=0.01), seen("a", margin=0.08), seen("a", margin=0.01)]
        self.assertEqual(["none", "none", "accepted"], self.events(tracker, frames))

    def test_without_edges_only_clear_results_count_as_a_card(self):
        tracker = ScanTracker(min_margin=0.05)
        self.assertEqual(["none"] * 4, self.events(tracker, [seen("a", margin=0.01, edges=False)] * 4))
        self.assertEqual(["none", "none", "accepted"], self.events(tracker, [seen("b", margin=0.1, edges=False)] * 3))

    def test_unclear_frames_of_the_held_card_do_not_count_it_again(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("a")] * 3 + [seen("a", margin=0.01, edges=False)] * 2 + [seen("a")] * 3
        self.assertEqual(["none", "none", "accepted"] + ["none"] * 5, self.events(tracker, frames))

    def test_a_lying_card_with_wandering_guesses_is_suggested_once(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = ([seen("a", margin=0.01)] * 3 + [seen("b", margin=0.01)] * 4 + [seen("c", margin=0.02)] * 4
                  + [seen("a", margin=0.01)] * 4)
        self.assertEqual(["none", "none", "review"] + ["none"] * 12, self.events(tracker, frames))

    def test_after_a_review_the_next_card_counts_once_the_slot_was_empty(self):
        tracker = ScanTracker(min_margin=0.05)
        frames = [seen("a", margin=0.01)] * 3 + [seen(None)] * 2 + [seen("b", margin=0.01)] * 3
        self.assertEqual(["none", "none", "review", "none", "none", "none", "none", "review"],
                         self.events(tracker, frames))


def empty_slot() -> Recognition:
    return Recognition(corners=CORNERS, candidates=[], margin=0.0)


class SheetScanTest(unittest.TestCase):
    def test_cards_side_by_side_each_count_once(self):
        scan = SheetScan(min_margin=0.05)
        decisions = []
        for _ in range(5):
            views, found = scan.observe("grid", [seen("a"), seen("b"), empty_slot()])
            decisions += [(decision.slot, decision.event.value) for decision in found]
        self.assertEqual([(0, "accepted"), (1, "accepted")], decisions)
        self.assertEqual(["counted", "counted", "empty"], [view.status.value for view in views])

    def test_a_card_counts_again_after_its_slot_was_empty_once(self):
        scan = SheetScan(min_margin=0.05)
        frames = [[seen("a")]] * 3 + [[empty_slot()]] + [[seen("a")]] * 3
        events = [[decision.event.value for decision in scan.observe("single", frame)[1]] for frame in frames]
        self.assertEqual([[], [], ["accepted"], [], [], [], ["accepted"]], events)

    def test_a_released_slot_counts_the_same_card_again_without_an_empty_frame(self):
        scan = SheetScan(min_margin=0.05)
        events = [[decision.event.value for decision in scan.observe("feeder", [seen("a")])[1]] for _ in range(3)]
        scan.release(0)
        scan.release(5)
        events += [[decision.event.value for decision in scan.observe("feeder", [seen("a")])[1]] for _ in range(3)]
        self.assertEqual([[], [], ["accepted"], [], [], ["accepted"]], events)

    def test_a_held_slot_neither_counts_nor_lets_its_card_go_and_takes_the_new_likeness_after(self):
        scan = SheetScan(min_margin=0.05)
        card, lit = np.full((22, 16), 120, np.float32), np.full((22, 16), 200, np.float32)
        for _ in range(3):
            scan.observe("feeder", [seen("a")], [card])
        scan.hold(0)
        events = [[d.event.value for d in scan.observe("feeder", [seen("b")], [lit])[1]] for _ in range(4)]
        scan.unhold(0)
        events += [[d.event.value for d in scan.observe("feeder", [seen("a")], [card + 2])[1]] for _ in range(4)]
        self.assertEqual([[]] * 8, events)

    def test_an_uncertain_card_shows_as_review(self):
        scan = SheetScan(min_margin=0.05)
        for _ in range(4):
            views, _ = scan.observe("grid", [seen("a", margin=0.01), seen("b")])
        self.assertEqual(["review", "counted"], [view.status.value for view in views])

    def test_a_decided_card_is_settled_while_its_slot_looks_the_same(self):
        scan = SheetScan(min_margin=0.05)
        card, hand = np.full((22, 16), 120, np.float32), np.full((22, 16), 60, np.float32)
        self.assertIsNone(scan.settled("grid", 0, card))
        for _ in range(3):
            scan.observe("grid", [seen("a"), empty_slot()], [card, None])
        self.assertEqual("a", scan.settled("grid", 0, card + 3).candidates[0].oracle_id)
        self.assertIsNone(scan.settled("grid", 0, hand))
        self.assertIsNone(scan.settled("grid", 1, card))
        self.assertIsNone(scan.settled("single", 0, card))
        scan.observe("grid", [empty_slot(), empty_slot()], [None, None])
        self.assertIsNone(scan.settled("grid", 0, card))

    def test_a_card_swapped_behind_a_hand_counts(self):
        scan = SheetScan(min_margin=0.05)
        frames = [[seen("a")]] * 3 + [[seen("hand", margin=0.01)]] + [[seen("b")]] * 3
        events = [[decision.event.value for decision in scan.observe("single", frame, [None])[1]] for frame in frames]
        self.assertEqual([[], [], ["accepted"], [], [], [], ["accepted"]], events)

    def test_a_stack_counts_each_card_even_the_same_one_again(self):
        scan = SheetScan(min_margin=0.05)
        top, hand, next_card = (np.full((22, 16), value, np.float32) for value in (120, 40, 124))
        frames = ([(seen("a"), top)] * 3 + [(seen("a"), None)] * 2 + [(seen("hand", margin=0.01), hand)]
                  + [(seen("a"), next_card)] * 3 + [(seen("a"), None)] * 2)
        events = [[decision.event.value for decision in scan.observe("single", [recognition], [print_])[1]]
                  for recognition, print_ in frames]
        self.assertEqual([[], [], ["accepted"], [], [], [], [], [], ["accepted"], [], []], events)

    def test_small_changes_of_a_lying_card_do_not_count_it_again(self):
        scan = SheetScan(min_margin=0.05)
        card, drifted = np.full((22, 16), 120, np.float32), np.full((22, 16), 135, np.float32)
        frames = [(card,)] * 3 + [(drifted,)] * 4
        events = [scan.observe("single", [seen("a")], [print_])[1] for print_, in frames]
        self.assertEqual(1, sum(len(found) for found in events))

    def test_a_slot_is_moving_while_it_changes_between_frames(self):
        scan = SheetScan(min_margin=0.05)
        card, hand = np.full((22, 16), 120, np.float32), np.full((22, 16), 60, np.float32)
        self.assertFalse(scan.moving("single", 0, card))
        for _ in range(3):
            scan.observe("single", [seen("a")], [card], [card])
        self.assertFalse(scan.moving("single", 0, card + 2))
        self.assertTrue(scan.moving("single", 0, hand))
        shadow = card - 15
        self.assertTrue(scan.moving("single", 0, shadow))
        views, _ = scan.observe("single", [empty_slot()], [None], [shadow], [shadow])
        self.assertEqual("moving", views[0].status.value)
        self.assertEqual("a", scan.settled("single", 0, card).candidates[0].oracle_id)
        views, _ = scan.observe("single", [empty_slot()], [None], [hand], [hand])
        self.assertIsNone(scan.settled("single", 0, card))
        self.assertFalse(scan.moving("grid", 0, hand))

    def test_a_sheet_lost_for_a_moment_keeps_its_counted_cards(self):
        scan = SheetScan(min_margin=0.05)
        for _ in range(3):
            scan.observe("grid", [seen("a"), seen("b")])
        self.assertTrue(scan.sheet_recent)
        self.assertEqual(([], []), scan.observe(None, []))
        decisions = [scan.observe("grid", [seen("a"), seen("b")])[1] for _ in range(4)]
        self.assertEqual([[], [], [], []], decisions)

    def test_a_sheet_long_gone_lets_free_scanning_take_over(self):
        scan = SheetScan(min_margin=0.05)
        scan.observe("grid", [seen("a")])
        for _ in range(10):
            scan.observe(None, [])
        self.assertFalse(scan.sheet_recent)
        events = [scan.observe(None, [seen("c")])[1] for _ in range(3)]
        self.assertEqual(1, len(events[-1]))

    def test_another_sheet_starts_afresh(self):
        scan = SheetScan(min_margin=0.05)
        for _ in range(3):
            scan.observe("single", [seen("a")])
        events = [scan.observe("grid", [seen("a"), empty_slot()])[1] for _ in range(3)]
        self.assertEqual([0, 0, 1], [len(found) for found in events])


class CandidateTest(unittest.TestCase):
    def test_basic_lands_are_known_by_their_type_line(self):
        def candidate(type_line: str) -> Candidate:
            return Candidate(oracle_id="o", name="n", similarity=0.9, printing_id="p", set_code="s",
                             collector_number="1", image_normal=None, type_line=type_line)

        self.assertTrue(candidate("Basic Land — Forest").basic_land)
        self.assertTrue(candidate("Basic Snow Land — Island").basic_land)
        self.assertFalse(candidate("Land — Forest Island").basic_land)
        self.assertFalse(candidate("Creature — Elf Druid").basic_land)
