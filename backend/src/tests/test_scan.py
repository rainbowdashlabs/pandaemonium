import unittest

from recognition.scan import ScanEvent, ScanTracker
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
