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
    of them, else as one to review. Afterwards the same card counts again only after the frame was
    empty, or showed another card, for `gone_frames` frames, so one card held up is one copy.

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
        self._counted: str | None = None
        self._absent = 0

    def observe(self, recognition: Recognition) -> ScanOutcome:
        """Takes the recognition of the next frame and returns what, if anything, it decides."""
        top = recognition.candidates[0].oracle_id if recognition.candidates else None
        shows_card = top is not None and (recognition.corners is not None or recognition.margin >= self._min_margin)
        best = top if shows_card else None
        if top != self._counted:
            self._absent += 1
            if self._absent >= self._gone_frames:
                self._counted = None
        else:
            self._absent = 0
        if best is None:
            self._streak_card, self._streak, self._streak_certain = None, 0, False
            return ScanOutcome(ScanEvent.NONE, [])
        if best == self._streak_card:
            self._streak += 1
        else:
            self._streak_card, self._streak, self._streak_certain = best, 1, False
        self._streak_certain |= recognition.margin >= self._min_margin
        if self._streak < self._stable_frames or best == self._counted:
            return ScanOutcome(ScanEvent.NONE, recognition.candidates)
        self._counted = best
        self._absent = 0
        self._streak_card, self._streak = None, 0
        event = ScanEvent.ACCEPTED if self._streak_certain else ScanEvent.REVIEW
        self._streak_certain = False
        return ScanOutcome(event, recognition.candidates)
