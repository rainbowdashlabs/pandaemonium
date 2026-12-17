import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import cv2
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from db.captures import ScanCapture
from db.cards import Card
from db.collection import CollectionEntry
from db.decks import Deck, DeckCard
from recognition.embedding import Embedder
from recognition.ocr import NameCheck
from recognition.search import recognise_images
from services.card_import import TOKEN_LAYOUTS
from services.captures import COUNTED, DISMISSED, PICKED, CaptureRejected, own_capture
from services.collection import add_cards, change_entry
from services.decks import change_card

logger = logging.getLogger(__name__)

BATCH = 50
SAME = "same"
DIFFERS = "differs"
APPLIED = "applied"
IGNORED = "ignored"
RESCANNED = (COUNTED, PICKED, DISMISSED)


@dataclass
class RescanProgress:
    """How far a user's rescan has come: running or not, captures checked of all, and when it finished."""

    running: bool = False
    done: int = 0
    total: int = 0
    finished_at: datetime | None = None
    error: str | None = None


@dataclass
class Rescans:
    """
    The rescans of this backend process, at most one per user at a time (key None: an admin's
    rescan of all users), each in a thread of its own. Progress lives in memory; the results are
    stored on the captures themselves.
    """

    progress: dict[int | None, RescanProgress] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def start(self, user_id: int | None, work: Callable[[RescanProgress], None]) -> bool:
        """Starts the user's rescan unless one is running; returns whether it started."""
        with self.lock:
            current = self.progress.get(user_id)
            if current is not None and current.running:
                return False
            progress = RescanProgress(running=True)
            self.progress[user_id] = progress
        threading.Thread(target=self._run, args=(work, progress), name=f"rescan-{user_id}", daemon=True).start()
        return True

    @staticmethod
    def _run(work: Callable[[RescanProgress], None], progress: RescanProgress) -> None:
        try:
            work(progress)
        except Exception as error:
            logger.exception("A rescan failed")
            progress.error = type(error).__name__
        finally:
            progress.running = False
            progress.finished_at = datetime.now(UTC)


def rescan_user(session_factory: sessionmaker[Session], root: Path, embedder: Embedder, names: NameCheck | None,
                user_id: int | None, min_margin: float, progress: RescanProgress) -> None:
    """
    Recognises every labelled capture of the user (of all users for None, an admin's rescan) again with the current recognition (image
    search, OCR, artwork) on its kept image, a batch at a time, and stores what it sees and whether
    that differs: from the booked card (and the printing, where one was booked), or, for a dismissed
    review, when the current recognition is now certain of a card. Captures already applied or
    ignored keep that state unless the new result differs from what was seen before.
    """
    with session_factory() as session:
        owner = ScanCapture.user_id == user_id if user_id is not None else True
        ids = session.scalars(select(ScanCapture.id).where(owner, ScanCapture.outcome.in_(RESCANNED))
                              .order_by(ScanCapture.captured_at)).all()
    progress.total = len(ids)
    for start in range(0, len(ids), BATCH):
        with session_factory.begin() as session:
            captures = session.scalars(select(ScanCapture).where(ScanCapture.id.in_(ids[start:start + BATCH]))).all()
            readable = []
            for capture in captures:
                image = cv2.imread(str(root / capture.path))
                if image is not None:
                    readable.append((capture, image))
            found = recognise_images(session, embedder, [(image, None) for _, image in readable], names)
            for (capture, _), recognition in zip(readable, found):
                _store(capture, recognition.candidates[0] if recognition.candidates else None, recognition.margin,
                       min_margin)
        progress.done = min(len(ids), start + BATCH)


def _store(capture: ScanCapture, best, margin: float, min_margin: float) -> None:
    oracle_id = best.oracle_id if best else None
    printing_id = best.printing_id if best else None
    if capture.rescan_state in (APPLIED, IGNORED) and capture.rescan_oracle_id == oracle_id \
            and capture.rescan_printing_id == printing_id:
        return
    if capture.outcome == DISMISSED:
        differs = oracle_id is not None and margin >= min_margin
    else:
        differs = oracle_id != capture.oracle_id or (capture.printing_id is not None and printing_id != capture.printing_id)
    capture.rescan_oracle_id, capture.rescan_printing_id, capture.rescan_margin = oracle_id, printing_id, margin
    capture.rescan_state = DIFFERS if differs else SAME
    capture.rescanned_at = datetime.now(UTC)


def accuracy(session: Session, user_id: int) -> tuple[int, int]:
    """Of the user's rescanned review picks (cards a person chose), how many the current recognition gets right: (hits, picks)."""
    picks = select(ScanCapture).where(ScanCapture.user_id == user_id, ScanCapture.outcome == PICKED,
                                      ScanCapture.rescanned_at.is_not(None)).subquery()
    total = session.scalar(select(func.count()).select_from(picks)) or 0
    hits = session.scalar(select(func.count()).select_from(picks).where(picks.c.rescan_oracle_id == picks.c.oracle_id)) or 0
    return hits, total


def apply_rescan(session: Session, user_id: int, capture_id: str) -> ScanCapture:
    """
    Books the rescan's card in place of the one booked back then: one copy less of the old entry,
    one more of the new card at the same location, in the same finish, with the new printing where
    the old entry had one; in a deck the main board follows when the old card still lies there
    (tokens stay off it). The capture then
    carries the new card. Only a differing rescan of a capture still linked to its entry can be
    applied, and never one a person picked in the review list: that choice is the label rescans are
    measured against.
    """
    capture = own_capture(session, user_id, capture_id)
    if capture.outcome == PICKED:
        raise CaptureRejected("capture.picked")
    if capture.rescan_state != DIFFERS or capture.rescan_oracle_id is None:
        raise CaptureRejected("capture.nothingToApply")
    entry = session.get(CollectionEntry, capture.entry_id) if capture.entry_id else None
    if entry is None:
        raise CaptureRejected("capture.noEntry")
    old_oracle = entry.oracle_id
    location_id, foil, had_printing = entry.location_id, entry.foil, entry.printing_id is not None
    change_entry(session, entry, entry.quantity - 1, None, move=False)
    printing_id = capture.rescan_printing_id if had_printing else None
    new_entry = add_cards(session, user_id, capture.rescan_oracle_id, 1, location_id, printing_id, foil)
    deck = session.get(Deck, capture.deck_id) if capture.deck_id else None
    if deck is not None and deck.user_id == user_id and _on_main_board(session, deck, old_oracle):
        change_card(session, deck, old_oracle, "main", -1)
        card = session.get(Card, capture.rescan_oracle_id)
        if card is not None and card.layout not in TOKEN_LAYOUTS:
            change_card(session, deck, capture.rescan_oracle_id, "main", 1)
    capture.oracle_id, capture.printing_id, capture.entry_id = capture.rescan_oracle_id, printing_id, new_entry.id
    capture.rescan_state = APPLIED
    return capture


def _on_main_board(session: Session, deck: Deck, oracle_id: str) -> bool:
    return session.scalar(select(DeckCard.quantity).where(DeckCard.deck_id == deck.id, DeckCard.oracle_id == oracle_id,
                                                          DeckCard.board == "main")) is not None


def ignore_rescan(session: Session, user_id: int, capture_id: str) -> ScanCapture:
    """Leaves a differing rescan as it is; the next rescan only raises it again if it sees something else."""
    capture = own_capture(session, user_id, capture_id)
    if capture.rescan_state != DIFFERS:
        raise CaptureRejected("capture.nothingToApply")
    capture.rescan_state = IGNORED
    return capture
