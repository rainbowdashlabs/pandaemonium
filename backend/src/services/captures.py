import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy.orm import Session

from db.captures import ScanCapture
from recognition.detection import surrounding
from recognition.ocr import cards_named_like
from recognition.results import Candidate, Recognition
from recognition.search import nearest_cards

JPEG_QUALITY = 90
SURROUND_SUFFIX = "-surround"
COUNTED = "counted"
PICKED = "picked"
CHECKED = "checked"
DISMISSED = "dismissed"
OPEN = "open"
SUPERSEDED = "superseded"
OUTCOMES = (COUNTED, PICKED, CHECKED, DISMISSED, OPEN, SUPERSEDED)

logger = logging.getLogger(__name__)


class CaptureRejected(ValueError):
    """A change to a capture breaks a rule; the message is a key of the frontend's catalogue."""


def store_capture(session: Session, root: Path, user_id: int, recognition: Recognition, outcome: str, model: str,
                  *, entry_id: int | None = None, deck_id: int | None = None, foil: bool = False,
                  printing_id: str | None = None, template: str | None = None, slot: int | None = None,
                  written: list[Path] | None = None, frame: np.ndarray | None = None) -> ScanCapture | None:
    """
    Keeps a scan decision with its card image: the image as a JPEG under `root/<user>/<year-month>/`,
    the decision and how sure the recognition was in `scan_capture`. A counted card is labelled
    with its best candidate (and the printing booked); an open review stays unlabelled until it is
    answered (`label_capture`). Nothing is kept for a recognition without an image, or when the
    image cannot be written (logged): a capture never stops a scan. Each written file is added to
    `written`, so a caller whose transaction rolls back can remove it again. With the camera `frame`
    and the card's corners in it, the picture around the card is kept as well (`surrounding`).
    """
    if recognition.image is None:
        return None
    now = datetime.now(UTC)
    capture_id = str(uuid.uuid4())
    relative = Path(str(user_id), now.strftime("%Y-%m"), f"{capture_id}.jpg")
    target = root / relative
    try:
        encoded, data = cv2.imencode(".jpg", recognition.image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if not encoded:
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data.tobytes())
    except OSError:
        logger.exception("Keeping a scan image under %s failed", root)
        return None
    if written is not None:
        written.append(target)
    surround_path = _keep_surround(root, relative, frame, recognition.corners, written)
    best = recognition.candidates[0] if recognition.candidates else None
    capture = ScanCapture(
        id=capture_id, user_id=user_id, captured_at=now, path=relative.as_posix(), surround_path=surround_path,
        outcome=outcome,
        oracle_id=best.oracle_id if best is not None and outcome in (COUNTED, CHECKED) else None,
        printing_id=printing_id if outcome in (COUNTED, CHECKED) else None, foil=foil,
        similarity=best.similarity if best is not None else None, margin=recognition.margin,
        read_name=recognition.read_name, read_confidence=recognition.read_confidence,
        name_similarity=recognition.name_similarity,
        candidates=[{"oracle_id": candidate.oracle_id, "name": candidate.name, "printing_id": candidate.printing_id,
                     "similarity": round(candidate.similarity, 4)} for candidate in recognition.candidates],
        template=template, slot=slot, model=model, entry_id=entry_id, deck_id=deck_id)
    session.add(capture)
    session.flush()
    return capture


def _keep_surround(root: Path, relative: Path, frame: np.ndarray | None, corners, written: list[Path] | None) -> str | None:
    """Writes the picture around the card next to the card image; its relative path, or None without one or when writing fails (logged)."""
    if frame is None or not corners:
        return None
    around = surrounding(frame, corners)
    if around is None:
        return None
    surround = relative.with_name(f"{relative.stem}{SURROUND_SUFFIX}.jpg")
    try:
        encoded, data = cv2.imencode(".jpg", around, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if not encoded:
            return None
        (root / surround).write_bytes(data.tobytes())
    except OSError:
        logger.exception("Keeping a scan's surroundings under %s failed", root)
        return None
    if written is not None:
        written.append(root / surround)
    return surround.as_posix()


def own_capture(session: Session, user_id: int, capture_id: str) -> ScanCapture:
    """The user's capture of this id; another user's counts as missing."""
    try:
        capture = session.get(ScanCapture, str(uuid.UUID(capture_id)))
    except ValueError:
        capture = None
    if capture is None or capture.user_id != user_id:
        raise CaptureRejected("capture.notFound")
    return capture


def open_capture(session: Session, user_id: int, capture_id: str) -> ScanCapture:
    """The user's capture of this id while its review is still open; refused once answered."""
    capture = own_capture(session, user_id, capture_id)
    if capture.outcome != OPEN:
        raise CaptureRejected("capture.answered")
    return capture


def supersede_capture(session: Session, user_id: int, capture_id: str) -> None:
    """Marks an open review as replaced by a newer one of the same card, so it counts as neither answer."""
    open_capture(session, user_id, capture_id).outcome = SUPERSEDED


def label_capture(session: Session, user_id: int, capture_id: str, oracle_id: str | None, *,
                  printing_id: str | None = None, foil: bool = False, entry_id: int | None = None,
                  deck_id: int | None = None, checked: bool = False) -> ScanCapture:
    """
    Answers an open review: the card picked (with the printing and finish booked and where it went)
    labels the capture as picked, or as checked when it only counted for a deck check (`checked`);
    no card labels it as dismissed. Only open captures can be answered.
    """
    capture = open_capture(session, user_id, capture_id)
    capture.outcome = (CHECKED if checked else PICKED) if oracle_id else DISMISSED
    capture.oracle_id, capture.printing_id, capture.foil = oracle_id, printing_id, foil
    capture.entry_id, capture.deck_id = entry_id, deck_id
    return capture


def delete_captures(session: Session, root: Path, captures: list[ScanCapture]) -> int:
    """Deletes captures with their image files; returns how many."""
    for capture in captures:
        (root / capture.path).unlink(missing_ok=True)
        if capture.surround_path:
            (root / capture.surround_path).unlink(missing_ok=True)
        if capture.gloss_path:
            (root / capture.gloss_path).unlink(missing_ok=True)
        session.delete(capture)
    session.flush()
    return len(captures)


def used_bytes(root: Path, user_id: int) -> int:
    """The space the user's capture images take."""
    folder = root / str(user_id)
    return sum(path.stat().st_size for path in folder.rglob("*.jpg")) if folder.exists() else 0


def more_candidates(session: Session, embedder, root: Path, user_id: int, capture_id: str, exclude: list[str],
                    limit: int, min_similarity: float = 0.75) -> list[tuple[Candidate, bool]]:
    """
    The next cards for an open review, leaving out the cards already offered: first the cards
    whose name is like the name read on it by at least `min_similarity` (`cards_named_like`), so a
    card the image search misses but whose name was read in part comes up, then the cards that
    look most like its kept image, searched again for `limit` cards beyond those in `exclude`. A
    search walks a fixed number of printings, so far down the list fewer cards may come back. Each
    card comes with whether it was found by its name (its similarity is then the name's).
    """
    capture = open_capture(session, user_id, capture_id)
    image = cv2.imread(str(root / capture.path)) if capture.path else None
    if image is None:
        raise CaptureRejected("capture.noImage")
    named = [candidate for candidate in cards_named_like(session, capture.read_name or "", min_similarity)
             if candidate.oracle_id not in exclude]
    taken = set(exclude) | {candidate.oracle_id for candidate in named}
    vector = embedder.embed([image])[0]
    found, _ = nearest_cards(session, vector, embedder.name, cards=len(taken) + limit)
    pictured = [(candidate, False) for candidate in found if candidate.oracle_id not in taken]
    return [*((candidate, True) for candidate in named), *pictured][:limit]


def keep_gloss(root: Path, capture: ScanCapture, image: np.ndarray) -> None:
    """
    Keeps the card as the sorter's gloss light showed it next to its capture (`<capture>-gloss.jpg`),
    so the foil check can be judged later on the kept images; an image that cannot be written
    keeps nothing (logged).
    """
    relative = Path(capture.path).with_name(f"{Path(capture.path).stem}-gloss.jpg")
    try:
        encoded, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if not encoded:
            return
        (root / relative).write_bytes(data.tobytes())
    except OSError:
        logger.exception("Keeping a gloss image under %s failed", root)
        return
    capture.gloss_path = relative.as_posix()


def label_finish(session: Session, user_id: int, capture_id: str, entry_id: int | None, foil: bool | None,
                 source: str | None) -> ScanCapture | None:
    """
    Records on a counted card's capture what the foil check found: the finish where it was sure,
    the entry that holds the copy now, and the signal that decided (`finishes`, `collector`, `gloss`,
    or `unsure` when none was sure, so such cards can be found and labelled later). A capture of
    another user is left alone.
    """
    capture = session.get(ScanCapture, capture_id)
    if capture is None or capture.user_id != user_id:
        return None
    if foil is not None:
        capture.foil = foil
    if entry_id is not None:
        capture.entry_id = entry_id
    capture.foil_source = source or "unsure"
    return capture


def relink_capture(session: Session, user_id: int, capture_id: str, entry_id: int) -> None:
    """Points a counted card's capture at the entry that holds its copy now, after the copy moved; another user's capture is left alone."""
    capture = session.get(ScanCapture, capture_id)
    if capture is not None and capture.user_id == user_id:
        capture.entry_id = entry_id
