import threading
from dataclasses import dataclass
from enum import StrEnum

import cv2
import numpy as np

from recognition.results import Candidate, Recognition


class ScanEvent(StrEnum):
    """What a frame changes in a scan: nothing yet, a card to add, or a card to check by hand."""

    NONE = "none"
    ACCEPTED = "accepted"
    REVIEW = "review"


@dataclass(frozen=True)
class ScanOutcome:
    event: ScanEvent
    candidates: list[Candidate]


REVIEW_CANDIDATES = 6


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

    A card to review offers the candidates of the deciding frame and, after them, every other card
    that was the top guess in a frame since the card came (the card counted before it is left out,
    however long it still lay there), most often first (up to
    REVIEW_CANDIDATES), so a card that some frames recognised, by its picture or its name line,
    is there to pick even when an uncertain neighbour won the streak.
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
        self._tops: dict[str, list] = {}

    @property
    def counted(self) -> str | None:
        """The card counted last, while it has not left the frame since."""
        return self._counted

    def release(self) -> None:
        """Treats the counted card as gone, so the next card counts even if it is the same card."""
        self._counted = None
        self._absent = 0
        self._tops = {}

    def observe(self, recognition: Recognition) -> ScanOutcome:
        """Takes the recognition of the next frame and returns what, if anything, it decides."""
        top = recognition.candidates[0].oracle_id if recognition.candidates else None
        certain = recognition.margin >= self._min_margin
        best = top if top is not None and (recognition.corners is not None or certain) else None
        if best is None:
            self._absent = 0 if top is not None and top == self._counted else self._absent + 1
            if self._absent >= self._gone_frames:
                self._counted = None
                self._tops = {}
            self._reset_streak()
            return ScanOutcome(ScanEvent.NONE, [])
        self._absent = 0
        if best != self._counted:
            seen = self._tops.setdefault(best, [0, recognition.candidates[0]])
            seen[0] += 1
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
        candidates = recognition.candidates if event == ScanEvent.ACCEPTED else self._offered(recognition.candidates)
        self._reset_streak()
        self._tops = {}
        return ScanOutcome(event, candidates)

    def _offered(self, candidates: list[Candidate]) -> list[Candidate]:
        """The deciding frame's candidates, then the other top guesses since the card came, most often first."""
        shown = {candidate.oracle_id for candidate in candidates}
        others = sorted((entry for oracle_id, entry in self._tops.items() if oracle_id not in shown),
                        key=lambda entry: -entry[0])
        return [*candidates, *(candidate for _, candidate in others)][:REVIEW_CANDIDATES]

    def _may_count(self, best: str) -> bool:
        if self._counted is None:
            return True
        return best != self._counted and self._certain_streak >= self._stable_frames

    def _reset_streak(self) -> None:
        self._streak_card, self._streak, self._streak_certain, self._certain_streak = None, 0, False, 0


class SlotStatus(StrEnum):
    """What a slot shows: nothing, something in motion, a card not decided yet, a card counted, or a card sent to review."""

    EMPTY = "empty"
    MOVING = "moving"
    SEEN = "seen"
    COUNTED = "counted"
    REVIEW = "review"


@dataclass(frozen=True)
class SlotDecision:
    slot: int
    event: ScanEvent
    candidates: list[Candidate]


@dataclass(frozen=True)
class SlotView:
    recognition: Recognition
    status: SlotStatus


FINGERPRINT_SIZE = (16, 22)
SAME_SLOT_DIFFERENCE = 10.0
CHANGED_SLOT_DIFFERENCE = 25.0
STEADY_DIFFERENCE = 10.0
LOST_SHEET_FRAMES = 10


def fingerprint(image: np.ndarray) -> np.ndarray:
    """A tiny grey thumbnail of a slot image, to tell whether a slot still shows what was searched."""
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.resize(grey, FINGERPRINT_SIZE, interpolation=cv2.INTER_AREA).astype(np.float32)


class _Slots:
    """The trackers of one set of slots (a sheet's, or the single one without a sheet), with each slot's last search."""

    def __init__(self, count: int, min_margin: float, gone_frames: int):
        self.trackers = [ScanTracker(min_margin, gone_frames=gone_frames) for _ in range(count)]
        self.last: list[Recognition | None] = [None] * count
        self.prints: list[np.ndarray | None] = [None] * count
        self.decided: list[np.ndarray | None] = [None] * count
        self.previous: list[np.ndarray | None] = [None] * count
        self.kinds = [SlotStatus.SEEN] * count
        self.rebase = [False] * count

    def observe(self, recognitions: list[Recognition], prints: list[np.ndarray | None],
                moving: list[np.ndarray | None], held: set[int] = frozenset()) -> tuple[list[SlotView], list[SlotDecision]]:
        views, decisions = [], []
        for slot, (tracker, recognition) in enumerate(zip(self.trackers, recognitions)):
            changed = prints[slot] if prints[slot] is not None else moving[slot]
            if slot in held:
                self.rebase[slot] = True
                counted = tracker.counted is not None
                views.append(SlotView(recognition, self.kinds[slot] if counted else SlotStatus.SEEN))
                continue
            if self.rebase[slot] and tracker.counted is not None and changed is not None:
                self.decided[slot] = changed
            self.rebase[slot] = False
            decided = self.decided[slot]
            if tracker.counted is not None and decided is not None and changed is not None \
                    and float(np.abs(decided - changed).mean()) >= CHANGED_SLOT_DIFFERENCE:
                tracker.release()
                self.decided[slot] = None
            if moving[slot] is not None:
                views.append(SlotView(recognition, SlotStatus.MOVING))
                continue
            outcome = tracker.observe(recognition)
            if outcome.event != ScanEvent.NONE:
                decisions.append(SlotDecision(slot, outcome.event, outcome.candidates))
                self.kinds[slot] = SlotStatus.COUNTED if outcome.event == ScanEvent.ACCEPTED else SlotStatus.REVIEW
                self.decided[slot] = prints[slot] if prints[slot] is not None else self.prints[slot]
            views.append(SlotView(recognition, self._status(slot, tracker, recognition)))
            if not recognition.candidates:
                self.last[slot], self.prints[slot], self.decided[slot] = None, None, None
            elif prints[slot] is not None:
                self.last[slot], self.prints[slot] = recognition, prints[slot]
        return views, decisions

    def _status(self, slot: int, tracker: ScanTracker, recognition: Recognition) -> SlotStatus:
        if not recognition.candidates:
            return SlotStatus.EMPTY
        if tracker.counted is not None and tracker.counted == recognition.candidates[0].oracle_id:
            return self.kinds[slot]
        return SlotStatus.SEEN


class SheetScan:
    """
    A scan over the slots in view: one `ScanTracker` per slot of the scan sheet (or a single one
    without a sheet), so cards lying side by side on a grid each count once, and a card counts
    again only after its own slot was empty. On a sheet one empty frame is enough for a card to
    have left, since an empty slot shows bare paper; without a sheet the tracker's default applies.

    A slot whose card is decided (counted or sent to review) need not be searched again while it
    looks as it did at its last search: `settled` compares a tiny thumbnail (`fingerprint`) and
    returns the last recognition only if the mean grey difference stays below
    SAME_SLOT_DIFFERENCE. A hand reaching in or a swapped card changes the thumbnail, so the slot
    is searched again.

    Cards can be scanned off a stack: once a slot looks clearly different (by
    CHANGED_SLOT_DIFFERENCE) from when its card was decided, a hand took the top card or put a new
    one down, so the decided card counts as gone and the next card counts once it lies still, even
    the same card again. A hand that only rests on a card a moment counts it twice; the scan page's
    undo takes that back.

    A slot only counts while it holds still: `moving` compares a slot's thumbnail with the one of
    the frame before, and a slot that changed by STEADY_DIFFERENCE or more (a hand reaching in, a
    card being put down, a shadow) is frozen for that frame: neither searched nor fed to its
    tracker, so a hand never passes for a card and a passing shadow does not count a card again.
    Only a change against the decided card by CHANGED_SLOT_DIFFERENCE releases it, in motion or not.

    A sheet lost for a few frames (markers covered by a hand, motion blur) keeps its slots' state:
    while a sheet was seen within LOST_SHEET_FRAMES frames, `sheet_recent` is true and such frames
    are neither searched nor counted (`observe` with no recognitions), so the cards on the sheet do
    not count again when it reappears. Only a different sheet starts afresh. A rejected booking
    after `observe` leaves the trackers as they are: those cards are not offered again until they
    leave their slot.
    """

    def __init__(self, min_margin: float):
        self._min_margin = min_margin
        self._template: str | None = None
        self._sheet: _Slots | None = None
        self._free = _Slots(1, min_margin, gone_frames=2)
        self._since_sheet = LOST_SHEET_FRAMES
        self._released: set[int] = set()
        self._held: set[int] = set()
        self.decided_slots: list[int] = []
        self._releasing = threading.Lock()

    def hold(self, slot: int) -> None:
        """
        Keeps a sheet's slot as it is while something lights it up on purpose (the sorter's gloss
        light): its frames are neither counted nor taken as the card leaving. The first frame after
        `unhold` becomes the decided card's new likeness, so the light going off does not count it
        again either.
        """
        with self._releasing:
            self._held.add(slot)

    def unhold(self, slot: int) -> None:
        with self._releasing:
            self._held.discard(slot)

    def release(self, slot: int) -> None:
        """
        Treats the card decided in a sheet's slot as gone, so the next card counts there even if it is
        the same card: for a machine that swaps the card in the slot without the slot ever showing
        empty. Safe from another thread than the one scanning: the release is applied at the start of
        the next `observe`.
        """
        with self._releasing:
            self._released.add(slot)

    def _apply_releases(self) -> None:
        with self._releasing:
            released, self._released = self._released, set()
        for slot in released:
            if self._sheet is not None and slot < len(self._sheet.trackers):
                self._sheet.trackers[slot].release()
                self._sheet.decided[slot] = None
                self._sheet.last[slot], self._sheet.prints[slot] = None, None

    @property
    def sheet_recent(self) -> bool:
        """Whether a sheet was in view within the last LOST_SHEET_FRAMES frames."""
        return self._sheet is not None and self._since_sheet < LOST_SHEET_FRAMES

    def moving(self, template: str, slot: int, print_: np.ndarray) -> bool:
        """Whether the slot changed since the frame before; a slot not seen in the frame before holds still."""
        state = self._sheet
        if template != self._template or state is None or slot >= len(state.previous):
            return False
        previous = state.previous[slot]
        return previous is not None and float(np.abs(previous - print_).mean()) >= STEADY_DIFFERENCE

    def settled(self, template: str, slot: int, print_: np.ndarray) -> Recognition | None:
        """The last recognition of a slot whose decided card still lies there unchanged, else None."""
        state = self._sheet
        if template != self._template or state is None or slot >= len(state.trackers):
            return None
        last, known = state.last[slot], state.prints[slot]
        if last is None or known is None or state.trackers[slot].counted != last.candidates[0].oracle_id:
            return None
        return last if float(np.abs(known - print_).mean()) < SAME_SLOT_DIFFERENCE else None

    def observe(self, template: str | None, recognitions: list[Recognition],
                prints: list[np.ndarray | None] | None = None,
                current: list[np.ndarray | None] | None = None,
                moving: list[np.ndarray | None] | None = None) -> tuple[list[SlotView], list[SlotDecision]]:
        """
        Feeds each slot's tracker with its recognition; returns every slot's state and the decisions
        of this frame. `prints` holds the fingerprint of each slot searched in this frame (None for
        a slot answered by `settled` or skipped as moving), `current` every occupied slot's
        fingerprint in this frame, for `moving` in the next, and `moving` the fingerprint of each
        slot in motion (None for the others). No recognitions mark a frame whose sheet is out of sight.
        `decided_slots` keeps the slots this frame decided, for a caller whose booking of them failed.
        """
        views, decisions = self._observe(template, recognitions, prints, current, moving)
        self.decided_slots = [decision.slot for decision in decisions]
        return views, decisions

    def _observe(self, template, recognitions, prints, current, moving):
        self._apply_releases()
        prints = prints if prints is not None else [None] * len(recognitions)
        moving = moving if moving is not None else [None] * len(recognitions)
        if template is None:
            self._since_sheet += 1
            if not recognitions:
                return [], []
            return self._free.observe(recognitions, prints, moving)
        self._since_sheet = 0
        if template != self._template or self._sheet is None or len(recognitions) != len(self._sheet.trackers):
            self._template = template
            self._sheet = _Slots(len(recognitions), self._min_margin, gone_frames=1)
        self._sheet.previous = list(current) if current is not None else [None] * len(recognitions)
        with self._releasing:
            held = set(self._held)
        return self._sheet.observe(recognitions, prints, moving, held)
