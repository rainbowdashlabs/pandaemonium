from dataclasses import dataclass, field
from pathlib import Path

import cv2
from sqlalchemy import select, true
from sqlalchemy.orm import Session

from db.captures import ScanCapture
from db.cards import Card
from recognition.embedding import Embedder
from recognition.ocr import NameCheck, NameReader, ReadName, best_name, match_name, names_of
from recognition.search import recognise_free, recognise_images
from services.captures import CHECKED, COUNTED, PICKED

BATCH = 50
LABELLED = (COUNTED, PICKED, CHECKED)
SHOWN_MISREADS = 25


class ReadOnce:
    """A name reader that reads the image it was last given only once, so the evaluation and the name check share one read."""

    def __init__(self, reader: NameReader):
        self._reader = reader
        self._last: tuple[object, ReadName] | None = None

    def read(self, card) -> ReadName:
        if self._last is None or self._last[0] is not card:
            self._last = (card, self._reader.read(card))
        return self._last[1]


@dataclass
class Score:
    """Of the captures one kind of evidence was tried on, how many it led to the labelled card."""

    tried: int = 0
    hits: int = 0

    def add(self, hit: bool) -> None:
        self.tried += 1
        self.hits += hit

    @property
    def rate(self) -> float:
        return self.hits / max(1, self.tried)


@dataclass
class Scores:
    """
    How each kind of evidence did on a group of labelled captures:

    - `image`, `image_top3`: the image search alone put the labelled card first, or among its candidates;
    - `name_read`: the name line read matches one of the labelled card's names by the minimum similarity;
    - `name_found`: the read text alone, through the name index, leads to the labelled card;
    - `combined`: image and name check together, as the app decides;
    - `certain`, `certain_wrong`: how many of those the app took as certain, and how many of them were wrong.
    """

    image: Score = field(default_factory=Score)
    image_top3: Score = field(default_factory=Score)
    name_read: Score = field(default_factory=Score)
    name_found: Score = field(default_factory=Score)
    combined: Score = field(default_factory=Score)
    certain: int = 0
    certain_wrong: int = 0


@dataclass
class CaptureEvaluation:
    """Recognition measured on the kept, labelled scan images: scores per outcome and in all, and the names misread."""

    captures: int = 0
    unreadable: int = 0
    ocr: bool = False
    surround: bool = False
    groups: dict[str, Scores] = field(default_factory=lambda: {"all": Scores(), COUNTED: Scores(), PICKED: Scores(),
                                                               CHECKED: Scores()})
    misreads: list[tuple[str, str, str]] = field(default_factory=list)


def evaluate_captures(session: Session, root: Path, embedder: Embedder, reader: NameReader | None, min_margin: float,
                      min_similarity: float, strong_similarity: float, user_id: int | None = None,
                      limit: int | None = None, surround: bool = False) -> CaptureEvaluation:
    """
    Recognises the kept images of labelled captures (counted cards and picked reviews, of one user
    or all) again, a batch at a time, and compares each kind of evidence with the card they were
    labelled with. Without a `reader` only the image search is measured. A counted card is labelled
    with what the recognition chose then, so its scores flatter; the picked reviews are the hard cases.
    With `surround` only captures that kept the camera picture around the card count, and the card
    is found and cut out of that picture again, so cutting out is measured too.
    """
    result = CaptureEvaluation(ocr=reader is not None, surround=surround)
    owner = ScanCapture.user_id == user_id if user_id is not None else true()
    once = ReadOnce(reader) if reader is not None else None
    kept = ScanCapture.surround_path.is_not(None) if surround else true()
    query = (select(ScanCapture.id).where(owner, kept, ScanCapture.outcome.in_(LABELLED),
                                          ScanCapture.oracle_id.is_not(None)).order_by(ScanCapture.captured_at))
    ids = session.scalars(query.limit(limit) if limit else query).all()
    for start in range(0, len(ids), BATCH):
        captures = session.scalars(select(ScanCapture).where(ScanCapture.id.in_(ids[start:start + BATCH]))
                                   .order_by(ScanCapture.captured_at)).all()
        readable = []
        for capture in captures:
            result.captures += 1
            image = cv2.imread(str(root / (capture.surround_path if surround else capture.path)))
            if image is None:
                result.unreadable += 1
            else:
                readable.append((capture, image))
        if surround:
            found = [recognise_free(session, embedder, image) for _, image in readable]
        else:
            found = recognise_images(session, embedder, [(image, None) for _, image in readable])
        for (capture, _), recognition in zip(readable, found):
            _score(session, result, capture, recognition, once, min_margin, min_similarity, strong_similarity)
    return result


def _score(session: Session, result: CaptureEvaluation, capture: ScanCapture, recognition, reader: ReadOnce | None,
           min_margin: float, min_similarity: float, strong_similarity: float) -> None:
    groups = [result.groups["all"], result.groups[capture.outcome]]
    expected = capture.oracle_id
    found = [candidate.oracle_id for candidate in recognition.candidates]
    decided = recognition
    if reader is not None and recognition.image is not None:
        reading = reader.read(recognition.image)
        own = best_name(reading.text, names_of(session, [expected]))
        anywhere = match_name(session, reading.text, [])
        read_hit = own is not None and own.similarity >= min_similarity
        found_hit = anywhere is not None and anywhere.oracle_id == expected and anywhere.similarity >= min_similarity
        for group in groups:
            group.name_read.add(read_hit)
            group.name_found.add(found_hit)
        if not read_hit:
            result.misreads.append((capture.outcome, reading.text, session.scalar(select(Card.name).where(
                Card.oracle_id == expected)) or expected))
        decided = NameCheck(reader, min_margin, min_similarity, strong_similarity).refine(
            session, recognition, recognition.image)
    hit = bool(decided.candidates) and decided.candidates[0].oracle_id == expected
    certain = bool(decided.candidates) and decided.margin >= min_margin
    for group in groups:
        group.image.add(bool(found) and found[0] == expected)
        group.image_top3.add(expected in found)
        group.combined.add(hit)
        group.certain += certain
        group.certain_wrong += certain and not hit


def report_captures(evaluation: CaptureEvaluation) -> str:
    """The capture evaluation as a table for the terminal, then a sample of misread names."""
    lines = [f"Labelled captures: {evaluation.captures}, unreadable images: {evaluation.unreadable}, "
             f"name line read: {'yes' if evaluation.ocr else 'no'}, "
             f"cut out again from the surroundings: {'yes' if evaluation.surround else 'no'}",
             f"{'':<28}" + "".join(f"{name:>12}" for name in evaluation.groups)]
    rows = [("image top 1", lambda scores: scores.image.rate), ("image top 3", lambda scores: scores.image_top3.rate)]
    if evaluation.ocr:
        rows += [("name read", lambda scores: scores.name_read.rate),
                 ("name alone finds the card", lambda scores: scores.name_found.rate)]
    rows += [("decided right", lambda scores: scores.combined.rate),
             ("taken as certain", lambda scores: scores.certain / max(1, scores.combined.tried)),
             ("wrong among certain", lambda scores: scores.certain_wrong / max(1, scores.certain))]
    for label, value in rows:
        lines.append(f"{label:<28}" + "".join(f"{value(scores):>12.1%}" for scores in evaluation.groups.values()))
    lines.append(f"{'captures':<28}" + "".join(f"{scores.combined.tried:>12}" for scores in evaluation.groups.values()))
    if evaluation.misreads:
        lines.append(f"Misread names ({len(evaluation.misreads)}, first {SHOWN_MISREADS}):")
        lines += [f"  {outcome:<8} read {read!r:<32} is {name}" for outcome, read, name in evaluation.misreads[:SHOWN_MISREADS]]
    return "\n".join(lines)
