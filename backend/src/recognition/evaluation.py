import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.cards import Card, Printing
from recognition.detection import decode_image
from recognition.embedding import Embedder
from recognition.ocr import NameCheck
from recognition.search import recognise

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
COPY_SUFFIX = re.compile(r"\s*\(\d+\)$")
THRESHOLDS = (0.0, 0.02, 0.03, 0.05, 0.08, 0.1, 0.15)


@dataclass
class Evaluation:
    """How well recognition did on labelled photos, and what a margin threshold would trade off."""

    photos: int = 0
    unknown_labels: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    detected: int = 0
    top1: int = 0
    top3: int = 0
    misses: list[tuple[str, str]] = field(default_factory=list)
    margins: list[tuple[float, bool]] = field(default_factory=list)
    ocr: bool = False

    def threshold_table(self) -> list[tuple[float, float, float]]:
        """Per threshold: the share of photos taken as certain, and the share of those that were wrong."""
        rows = []
        for threshold in THRESHOLDS:
            certain = [hit for margin, hit in self.margins if margin >= threshold]
            wrong = sum(1 for hit in certain if not hit)
            rows.append((threshold, len(certain) / max(1, len(self.margins)), wrong / max(1, len(certain))))
        return rows


def label_of(path: Path) -> str:
    """The card a photo shows, from its file name: `Sol Ring.jpg` or `Sol Ring (2).jpg`."""
    return COPY_SUFFIX.sub("", path.stem).strip()


def evaluate(session: Session, embedder: Embedder, folder: Path, names: NameCheck | None = None) -> Evaluation:
    """
    Recognises every photo in `folder`, whose file names are the names of the cards they show, and
    compares the result with that name. Names compare without case; a double-faced card's front
    face name and printed names (German ones, say) count. With `names` the name line is read as in
    the app, to compare recognition with and without it.
    """
    result = Evaluation(ocr=names is not None)
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        result.photos += 1
        label = label_of(path)
        expected = session.scalar(select(Card.oracle_id).where(
            (func.lower(Card.name) == label.lower()) | (func.lower(func.split_part(Card.name, " // ", 1)) == label.lower())))
        if expected is None:
            expected = session.scalar(select(Printing.oracle_id).where(
                (func.lower(Printing.printed_name) == label.lower())
                | (func.lower(func.split_part(Printing.printed_name, " // ", 1)) == label.lower())).limit(1))
        if expected is None:
            result.unknown_labels.append(path.name)
            continue
        frame = decode_image(path.read_bytes())
        if frame is None:
            result.unreadable.append(path.name)
            continue
        recognition = recognise(session, embedder, frame, names)
        if not recognition.candidates:
            result.misses.append((path.name, "—"))
            continue
        result.detected += recognition.corners is not None
        found = [candidate.oracle_id for candidate in recognition.candidates]
        hit = found[0] == expected
        result.top1 += hit
        result.top3 += expected in found
        if not hit:
            result.misses.append((path.name, recognition.candidates[0].name))
        result.margins.append((recognition.margin, hit))
    return result


def report(evaluation: Evaluation) -> str:
    """The evaluation as text for the terminal."""
    checked = max(1, evaluation.photos - len(evaluation.unknown_labels) - len(evaluation.unreadable))
    lines = [
        f"Photos: {evaluation.photos}, recognised: {len(evaluation.margins)}, card edges found: {evaluation.detected}, "
        f"name line read: {'yes' if evaluation.ocr else 'no'}",
        f"Top 1: {evaluation.top1 / checked:.1%}   Top 3: {evaluation.top3 / checked:.1%}",
    ]
    if evaluation.unknown_labels:
        lines.append(f"File names matching no card: {', '.join(evaluation.unknown_labels)}")
    if evaluation.unreadable:
        lines.append(f"Unreadable images: {', '.join(evaluation.unreadable)}")
    for name, found in evaluation.misses:
        lines.append(f"  miss: {name} → {found}")
    lines.append("RECOGNITION_MIN_MARGIN   taken as certain   wrong among them")
    for threshold, certain, wrong in evaluation.threshold_table():
        lines.append(f"  {threshold:<22.2f} {certain:>16.1%} {wrong:>18.1%}")
    return "\n".join(lines)
