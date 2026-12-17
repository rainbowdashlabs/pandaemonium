from dataclasses import dataclass
from enum import StrEnum

from recognition.search import Candidate, Recognition


class ScanEvent(StrEnum):
    """What a frame changes in a scan: nothing yet, a card to add, or a card to check by hand."""

    NONE = "none"
    ACCEPTED = "accepted"
    REVIEW = "review"


@dataclass(frozen=True)
class ScanOutcome:
    event: ScanEvent
    candidates: list[Candidate]


class ScanTracker:
    """
    Turns a stream of recognitions into decisions. A card counts once the same best card shows in
    `stable_frames` frames in a row: as accepted if its margin reached `min_margin` in at least one
    of them, else as one to review.

    After that, nothing counts until the card is gone: `gone_frames` frames in a row without a card.
    A card that lies still but is recognised unsteadily (its top guess wandering between similar
    printings or cards) therefore yields one decision, not a new suggestion every few seconds. Only a
    different card recognised with certainty in `stable_frames` frames in a row counts without a
    gap, for a card swapped so fast that no empty frame was seen.

    A frame shows a card when its edges were found, or, without edges (the guide frame's centre
    was searched), when the best card leads clearly; an empty table yields close, uncertain guesses.
    A counted card stays counted while it is the top guess, however unclear the frame, so a blurred
    moment while it is still held does not count it twice.
    """

    def __init__(self, min_margin: float, stable_frames: int = 3, gone_frames: int = 2):
        self._min_margin = min_margin
        self._stable_frames = stable_frames
        self._gone_frames = gone_frames
        self._streak_card: str | None = None
        self._streak = 0
        self._streak_certain = False
        self._certain_streak = 0
        self._counted: str | None = None
        self._absent = 0

    @property
    def counted(self) -> str | None:
        """The card counted last, while it has not left the frame since."""
        return self._counted

    def observe(self, recognition: Recognition) -> ScanOutcome:
        """Takes the recognition of the next frame and returns what, if anything, it decides."""
        top = recognition.candidates[0].oracle_id if recognition.candidates else None
        certain = recognition.margin >= self._min_margin
        best = top if top is not None and (recognition.corners is not None or certain) else None
        if best is None:
            self._absent = 0 if top is not None and top == self._counted else self._absent + 1
            if self._absent >= self._gone_frames:
                self._counted = None
            self._reset_streak()
            return ScanOutcome(ScanEvent.NONE, [])
        self._absent = 0
        if best == self._streak_card:
            self._streak += 1
        else:
            self._streak_card, self._streak, self._streak_certain, self._certain_streak = best, 1, False, 0
        self._streak_certain |= certain
        self._certain_streak = self._certain_streak + 1 if certain else 0
        if self._streak < self._stable_frames or not self._may_count(best):
            return ScanOutcome(ScanEvent.NONE, recognition.candidates)
        self._counted = best
        event = ScanEvent.ACCEPTED if self._streak_certain else ScanEvent.REVIEW
        self._reset_streak()
        return ScanOutcome(event, recognition.candidates)

    def _may_count(self, best: str) -> bool:
        if self._counted is None:
            return True
        return best != self._counted and self._certain_streak >= self._stable_frames

    def _reset_streak(self) -> None:
        self._streak_card, self._streak, self._streak_certain, self._certain_streak = None, 0, False, 0
