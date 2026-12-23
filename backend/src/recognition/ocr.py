import logging
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from threading import Lock, Thread

import cv2
import numpy as np
from sqlalchemy import exists, func, literal, select, text
from sqlalchemy.orm import Session

from db.cards import Card, Printing
from recognition.collector import (collector_area, collector_text, detail_image, find_printing, parse_collector,
                                   set_codes)
from recognition.results import Candidate, Recognition
from recognition.scan import SAME_SLOT_DIFFERENCE, fingerprint

NAME_TOP = 0.04
NAME_BOTTOM = 0.11
NAME_LEFT = 0.05
NAME_RIGHT = 0.78
LINE_HEIGHT = 48
NAME_SEARCH_BOTTOM = 0.2
NAME_SEARCH_LEFT = 0.4
NAME_MIN_WIDTH = 0.1
NAME_RIGHT_END = 0.8
NAME_DETECT_SIDE = 400
NAME_PART_MIN = 6
RETRY_MINUTES = 10
TRIGRAM_THRESHOLD = 0.3
NAME_POOL = 50
CACHED_READS = 32

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReadName:
    """The text OCR read on a card's name line, and how sure the reader was (0 to 1)."""

    text: str
    confidence: float


def name_line(card: np.ndarray) -> np.ndarray:
    """
    The name line of a straightened card image (portrait, the right way up): the strip at the top
    left of the frame, without the mana cost on the right, in grey, stretched to full contrast and
    scaled to LINE_HEIGHT pixels, the size the reader works best at.
    """
    height, width = card.shape[:2]
    strip = card[int(height * NAME_TOP):int(height * NAME_BOTTOM), int(width * NAME_LEFT):int(width * NAME_RIGHT)]
    grey = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    low, high = np.percentile(grey, (2, 98))
    stretched = np.clip((grey.astype(np.float32) - low) * (255.0 / max(high - low, 1.0)), 0, 255).astype(np.uint8)
    scale = LINE_HEIGHT / stretched.shape[0]
    resized = cv2.resize(stretched, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return cv2.cvtColor(resized, cv2.COLOR_GRAY2BGR)


class NameReader:
    """
    Reads the name line of a card with RapidOCR 3 on the CPU through onnxruntime: its text detector
    looks for the lines in the top NAME_SEARCH_BOTTOM of the card (scaled so its short side is
    NAME_DETECT_SIDE pixels, which reads best for its time), and the top line starting in the
    left NAME_SEARCH_LEFT is read with the Latin recogniser (umlauts, accents), so a crop that is a
    little off still finds the name. Where the detector finds no such line, the fixed name line
    (`name_line`) is read instead. The models are downloaded into `model_dir` once (this needs
    network) and loaded in the background: `start` begins that, and until they are ready, or when
    loading failed, `read` reads nothing, so a scan goes on without OCR instead of waiting or
    failing. A failed load is logged and tried again after RETRY_MINUTES on the next read. One card
    is read at a time, so the reader is safe to share between threads.
    """

    def __init__(self, model_dir: Path):
        self._model_dir = model_dir
        self._engine = None
        self._loading = False
        self._failed_at: datetime | None = None
        self._lock = Lock()

    def start(self) -> None:
        """Loads the model in a background thread unless it is loaded, loading, or failed less than RETRY_MINUTES ago."""
        with self._lock:
            recently_failed = self._failed_at is not None and datetime.now(UTC) - self._failed_at < timedelta(minutes=RETRY_MINUTES)
            if self._engine is not None or self._loading or recently_failed:
                return
            self._loading = True
        Thread(target=self.load, name="ocr-load", daemon=True).start()

    def load(self) -> bool:
        """Loads the model now; returns whether the reader is ready."""
        try:
            from rapidocr import RapidOCR
            from rapidocr.utils.typings import LangDet, LangRec, ModelType, OCRVersion
            self._model_dir.mkdir(parents=True, exist_ok=True)
            engine = RapidOCR(params={"Global.use_cls": False, "Global.model_root_dir": str(self._model_dir),
                                      "Det.lang_type": LangDet.EN, "Det.ocr_version": OCRVersion.PPOCRV4,
                                      "Det.model_type": ModelType.MOBILE, "Rec.model_type": ModelType.MOBILE,
                                      "Det.limit_type": "min", "Det.limit_side_len": NAME_DETECT_SIDE,
                                      "Rec.lang_type": LangRec.LATIN, "Rec.ocr_version": OCRVersion.PPOCRV5})
        except Exception:
            logger.exception("Loading the OCR model into %s failed", self._model_dir)
            with self._lock:
                self._loading, self._failed_at = False, datetime.now(UTC)
            return False
        with self._lock:
            self._engine, self._loading, self._failed_at = engine, False, None
        return True

    def read(self, card: np.ndarray) -> ReadName:
        """The name on a straightened card image; empty text with confidence 0 when nothing could be read or the model is not ready."""
        if self._engine is None:
            self.start()
            return ReadName("", 0.0)
        try:
            with self._lock:
                found = self._top_line(card)
                if found.text:
                    return found
                output = self._engine(name_line(card), use_det=False, use_cls=False, use_rec=True)
        except Exception:
            logger.exception("Reading a name line failed")
            return ReadName("", 0.0)
        texts, scores = getattr(output, "txts", None), getattr(output, "scores", None)
        if not texts:
            return ReadName("", 0.0)
        return ReadName(" ".join(str(texts[0]).split()), float(scores[0]))

    def read_lines(self, image: np.ndarray) -> list[str]:
        """
        Every line of text the detector finds in the image, top to bottom, the boxes of a line joined
        left to right; nothing when the model is not ready or reading fails (logged).
        """
        if self._engine is None:
            self.start()
            return []
        try:
            with self._lock:
                output = self._engine(image, use_det=True, use_cls=False, use_rec=True)
        except Exception:
            logger.exception("Reading text lines failed")
            return []
        boxes, texts = getattr(output, "boxes", None), getattr(output, "txts", None)
        if boxes is None or not texts:
            return []
        found = sorted(((float(box[:, 1].min()), float(box[:, 1].max()), float(box[:, 0].min()), str(text))
                        for box, text in zip(boxes, texts) if _letters(str(text))), key=lambda box: (box[0] + box[1]) / 2)
        lines: list[list[tuple[float, float, float, str]]] = []
        for box in found:
            if lines and lines[-1][0][0] <= (box[0] + box[1]) / 2 <= lines[-1][0][1]:
                lines[-1].append(box)
            else:
                lines.append([box])
        return [" ".join(" ".join(box[3] for box in sorted(line, key=lambda box: box[2])).split()) for line in lines]

    def _top_line(self, card: np.ndarray) -> ReadName:
        """
        The name as the detector finds it in the card's head: the top text box that starts in the
        left NAME_SEARCH_LEFT and is wide enough for a name, joined left to right with the boxes
        beside it on the same line (a name split in words), up to NAME_RIGHT_END, where the mana
        cost begins. Boxes without a letter or digit (specks, dots) and boxes starting inside the
        one before (the same word found twice) are left out. Its confidence is
        the lowest of the joined boxes.
        """
        head = card[:int(card.shape[0] * NAME_SEARCH_BOTTOM)]
        output = self._engine(head, use_det=True, use_cls=False, use_rec=True)
        boxes, texts, scores = getattr(output, "boxes", None), getattr(output, "txts", None), getattr(output, "scores", None)
        if boxes is None or not texts:
            return ReadName("", 0.0)
        width = head.shape[1]
        found = [(float(box[:, 0].min()), float(box[:, 0].max()), float(box[:, 1].min()), float(box[:, 1].max()),
                  str(text), float(score)) for box, text, score in zip(boxes, texts, scores) if _letters(str(text))]
        starts = [box for box in found if box[0] < width * NAME_SEARCH_LEFT and box[1] - box[0] > width * NAME_MIN_WIDTH]
        if not starts:
            return ReadName("", 0.0)
        top, bottom = min(starts, key=lambda box: box[2])[2:4]
        line = []
        for box in sorted(box for box in found if top <= (box[2] + box[3]) / 2 <= bottom and box[0] < width * NAME_RIGHT_END):
            if line and box[0] < (line[-1][0] + line[-1][1]) / 2:
                continue
            line.append(box)
        text = " ".join(" ".join(box[4] for box in line).split())
        return ReadName(text, min(box[5] for box in line))


@dataclass(frozen=True)
class NameMatch:
    """The card a read name belongs to, the language of the name that matched (`en` for the card's own name) and how closely (0 to 1)."""

    oracle_id: str
    lang: str
    similarity: float


def _letters(text: str) -> str:
    """The letters and digits of a text in lower case, with umlauts and accents folded (ä = a, ß = ss)."""
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("ß", "ss"))
    return "".join(character for character in decomposed if character.isalnum() and not unicodedata.combining(character))


def name_similarity(read: str, name: str) -> float:
    """How alike a read text and a name are, ignoring case, spaces, punctuation and umlauts, which OCR often gets wrong."""
    first, second = _letters(read), _letters(name)
    if not first or not second:
        return 0.0
    return SequenceMatcher(None, first, second).ratio()


def names_of(session: Session, oracle_ids: list[str]) -> list[tuple[str, str, str]]:
    """Every English and printed name of the given cards, as (card, language, name)."""
    if not oracle_ids:
        return []
    english = session.execute(select(Card.oracle_id, literal("en"), Card.name).where(Card.oracle_id.in_(oracle_ids))).all()
    printed = session.execute(select(Printing.oracle_id, Printing.lang, Printing.printed_name).distinct().where(
        Printing.oracle_id.in_(oracle_ids), Printing.printed_name.is_not(None))).all()
    return [*english, *printed]


def _closest_names(session: Session, read: str) -> list[tuple[str, str, str]]:
    """
    The NAME_POOL English and printed names closest to the read text by trigram word similarity,
    closest first: the best matching stretch of a name counts, so the front face of a double-faced
    card is found by its own name.
    """
    session.execute(text(f"SET LOCAL pg_trgm.word_similarity_threshold = {TRIGRAM_THRESHOLD}"))
    needle = literal(read)
    english = session.execute(select(Card.oracle_id, literal("en"), Card.name).where(needle.op("<%")(Card.name))
                              .order_by(func.word_similarity(needle, Card.name).desc()).limit(NAME_POOL)).all()
    printed = session.execute(select(Printing.oracle_id, Printing.lang, Printing.printed_name)
                              .where(needle.op("<%")(Printing.printed_name))
                              .order_by(func.word_similarity(needle, Printing.printed_name).desc()).limit(NAME_POOL)).all()
    return [*english, *printed]


def best_name(read: str, names: list[tuple[str, str, str]], prefer_lang: str | None = None) -> NameMatch | None:
    """The name most like the read text; on a tie the language `prefer_lang`, else the first listed."""
    best: NameMatch | None = None
    for oracle_id, lang, name in names:
        similarity = max(name_similarity(read, variant) for variant in {name, name.split(" // ")[0]})
        better = best is None or similarity > best.similarity or (
            similarity == best.similarity and lang == prefer_lang and best.lang != prefer_lang)
        if better:
            best = NameMatch(oracle_id, lang, similarity)
    return best


def containing_name(read: str, names: list[tuple[str, str, str]]) -> NameMatch | None:
    """
    The first of the names that begins or ends with the read text (its letters, at least
    NAME_PART_MIN of them), as a name line cut off at one end reads; front faces count. None if none does.
    """
    letters = _letters(read)
    if len(letters) < NAME_PART_MIN:
        return None
    for oracle_id, lang, name in names:
        variants = [_letters(variant) for variant in {name, name.split(" // ")[0]}]
        if any(variant.startswith(letters) or variant.endswith(letters) for variant in variants):
            return NameMatch(oracle_id, lang, name_similarity(read, name))
    return None


def match_name(session: Session, read: str, oracle_ids: Iterable[str]) -> NameMatch | None:
    """
    The card whose English name or printed name (a German one, say) the read text matches best:
    among all names of the given cards (the image search's candidates) and the closest names in the
    trigram index, so a card the image search missed is found too. The front face counts for
    double-faced cards; on a tie the English name wins. None when no text was read. Sets the
    trigram threshold for the rest of the transaction.
    """
    if not _letters(read):
        return None
    return best_name(read, [*names_of(session, list(oracle_ids)), *_closest_names(session, read)])


class NameCheck:
    """
    Checks an image search's result against the card's name line read by OCR, where the image alone
    is not enough:

    - When the best card does not lead by `min_margin`, a read name matching a card by
      `min_similarity` decides: a candidate of that name goes first and counts as certain, in the
      printing of the language read.
    - When the image is certain but its printing has a twin in another language with the same
      artwork (as nearly every printing has once German is imported; without a twin a certain
      image is not read at all), the name line is read too: a name matching a card by `strong_similarity` (a clearly
      read title is very likely right) decides the card as above, even against the image; a weaker
      read only picks the language among the best card's own names. A read that is only part of
      one of the best card's own names (a name line cut off at one end) confirms that card, in
      that name's language, even when another card bears the read text as its whole name.
    - A card the image search missed but whose name was read by `strong_similarity` counts as
      certain; with a weaker read it goes first for review.

    Otherwise the result stays as it was. One check belongs to one scan session: it remembers its
    CACHED_READS last reads, and reuses one only for a card image that looks the same (by a
    thumbnail) and that the image search takes for the same card, so a card in view is read once,
    not on every frame, and no read passes to another card or another user.
    """

    def __init__(self, reader: NameReader, min_margin: float, min_similarity: float, strong_similarity: float = 0.9):
        self._reader = reader
        self._min_margin = min_margin
        self._min_similarity = min_similarity
        self._strong_similarity = strong_similarity
        self._reads: list[tuple[str, np.ndarray, ReadName]] = []
        self._collectors: list[tuple[str, np.ndarray, list[str]]] = []
        self._sets: set[str] | None = None

    def refine(self, session: Session, recognition: Recognition, image: np.ndarray, frame: np.ndarray | None = None,
               turned: bool = False) -> Recognition:
        """
        The recognition, decided by the read name where that is needed and the name is clear. With
        the camera `frame` (and the card's corners in it; `turned` when the card image was searched
        upside down) the collector line is read too: a printing found by its set code and number
        whose card the image search or the read name points to as well goes first, in exactly that
        printing, and counts as certain.
        """
        if not recognition.candidates:
            return recognition
        best = recognition.candidates[0]
        certain = recognition.margin >= self._min_margin
        if certain and not self._has_twin(session, best):
            return recognition
        reading = self._read(image, best.oracle_id)
        read = reading.text
        recognition = replace(recognition, read_name=read or None, read_confidence=reading.confidence if read else None)
        match = match_name(session, read, [candidate.oracle_id for candidate in recognition.candidates])
        collector = self._collector(session, image, frame, recognition.corners, turned, best.oracle_id)
        if collector is not None:
            text, printing, lines = collector
            recognition = replace(recognition, read_collector=text, collector_lines=tuple(lines))
            if printing is not None and self._agrees(printing, recognition, match):
                return self._by_printing(session, recognition, printing, match)
        if match is None or match.similarity < self._min_similarity:
            return recognition
        strong = match.similarity >= self._strong_similarity
        if certain and match.oracle_id != best.oracle_id:
            part = containing_name(read, names_of(session, [best.oracle_id]))
            if part is not None:
                return replace(recognition, candidates=[in_language(session, best, part.lang), *recognition.candidates[1:]],
                               name_similarity=part.similarity)
        if certain and not strong:
            own = best_name(read, names_of(session, [best.oracle_id]), prefer_lang=best.lang)
            if own is None or own.similarity < self._min_similarity:
                return recognition
            return replace(recognition, candidates=[in_language(session, best, own.lang), *recognition.candidates[1:]],
                           name_similarity=own.similarity)
        known = [candidate for candidate in recognition.candidates if candidate.oracle_id == match.oracle_id]
        if known:
            first = in_language(session, known[0], match.lang)
            others = [candidate for candidate in recognition.candidates if candidate.oracle_id != match.oracle_id]
            return replace(recognition, candidates=[first, *others], margin=max(recognition.margin, self._min_margin),
                           name_similarity=match.similarity)
        found = candidate_of(session, match.oracle_id, match.lang)
        if found is None:
            return recognition
        return replace(recognition, candidates=[found, *recognition.candidates][:len(recognition.candidates)],
                       margin=self._min_margin if strong else 0.0, name_similarity=match.similarity)

    def _read(self, image: np.ndarray, seen_as: str) -> ReadName:
        """
        The read name of the card image, taken from an earlier read of an image that looked the same
        and was seen as the same card. Empty reads are not remembered, so a card in view while the
        model was still loading is read once it is ready.
        """
        thumbnail = fingerprint(image)
        for card, known, read in self._reads:
            if card == seen_as and float(np.abs(known - thumbnail).mean()) < SAME_SLOT_DIFFERENCE:
                return read
        read = self._reader.read(image)
        if read.text:
            self._reads = [(seen_as, thumbnail, read), *self._reads][:CACHED_READS]
        return read

    def _collector(self, session: Session, image: np.ndarray, frame: np.ndarray | None, corners, turned: bool,
                   seen_as: str) -> tuple[str, Printing | None, list[str]] | None:
        """
        The collector line read on the card in the frame, cut out at full detail, and the printing
        it names, if any; remembered like the name. The line is set code, number and language where
        they are made out (`collector_text`), else everything read there, followed by the raw lines.
        None without a frame, without corners, or when nothing is read there.
        """
        if frame is None or not corners:
            return None
        thumbnail = fingerprint(image)
        lines = next((known_lines for card, known, known_lines in self._collectors
                      if card == seen_as and float(np.abs(known - thumbnail).mean()) < SAME_SLOT_DIFFERENCE), None)
        if lines is None:
            detail = detail_image(frame, corners, turned)
            lines = self._reader.read_lines(collector_area(detail)) if detail is not None else []
            if lines:
                self._collectors = [(seen_as, thumbnail, lines), *self._collectors][:CACHED_READS]
        if not lines:
            return None
        if self._sets is None:
            self._sets = set_codes(session)
        parsed = parse_collector(lines, self._sets)
        if parsed is None:
            return " / ".join(lines), None, lines
        return collector_text(parsed), find_printing(session, parsed), lines

    def _agrees(self, printing: Printing, recognition: Recognition, match: NameMatch | None) -> bool:
        """Whether the image search's candidates or a name read by `min_similarity` point to the printing's card as well."""
        named = match is not None and match.similarity >= self._min_similarity and match.oracle_id == printing.oracle_id
        return named or any(candidate.oracle_id == printing.oracle_id for candidate in recognition.candidates)

    def _by_printing(self, session: Session, recognition: Recognition, printing: Printing,
                     match: NameMatch | None) -> Recognition:
        """The recognition decided for the printing read in the collector line: first, certain, the other cards after it."""
        similarity = next((candidate.similarity for candidate in recognition.candidates
                           if candidate.oracle_id == printing.oracle_id), 0.0)
        first = _as_candidate(printing, session.get(Card, printing.oracle_id), similarity)
        others = [candidate for candidate in recognition.candidates if candidate.oracle_id != printing.oracle_id]
        named = match.similarity if match is not None and match.oracle_id == printing.oracle_id else None
        return replace(recognition, candidates=[first, *others][:max(1, len(recognition.candidates))],
                       margin=max(recognition.margin, self._min_margin), name_similarity=named, printing_read=True)

    @staticmethod
    def _has_twin(session: Session, best: Candidate) -> bool:
        return session.scalar(select(exists().where(
            Printing.oracle_id == best.oracle_id, Printing.set_code == best.set_code,
            Printing.collector_number == best.collector_number, Printing.lang != best.lang))) or False


def _as_candidate(printing: Printing, card: Card, similarity: float) -> Candidate:
    return Candidate(oracle_id=card.oracle_id, name=card.name, similarity=similarity, printing_id=printing.scryfall_id,
                     set_code=printing.set_code, collector_number=printing.collector_number,
                     image_normal=printing.image_normal, type_line=card.type_line,
                     printed_name=printing.printed_name, lang=printing.lang)


def in_language(session: Session, candidate: Candidate, lang: str) -> Candidate:
    """The candidate in its printing's twin of that language (same set and number), else as it is."""
    if candidate.lang == lang:
        return candidate
    twin = session.scalar(select(Printing).where(
        Printing.oracle_id == candidate.oracle_id, Printing.set_code == candidate.set_code,
        Printing.collector_number == candidate.collector_number, Printing.lang == lang))
    if twin is None:
        return candidate
    return _as_candidate(twin, session.get(Card, candidate.oracle_id), candidate.similarity)


def cards_named_like(session: Session, read: str, min_similarity: float) -> list[Candidate]:
    """
    The cards whose English or printed name is like the read text by at least `min_similarity`
    (among the closest names in the trigram index), closest first, each once, in the printing of
    the language whose name matched; their `similarity` is that name similarity, not an image one.
    """
    if not _letters(read):
        return []
    best: dict[str, tuple[float, str]] = {}
    for oracle_id, lang, name in _closest_names(session, read):
        similarity = max(name_similarity(read, variant) for variant in {name, name.split(" // ")[0]})
        if similarity >= min_similarity and similarity > best.get(oracle_id, (0.0, ""))[0]:
            best[oracle_id] = (similarity, lang)
    found = []
    for oracle_id, (similarity, lang) in sorted(best.items(), key=lambda item: -item[1][0]):
        candidate = candidate_of(session, oracle_id, lang)
        if candidate is not None:
            found.append(replace(candidate, similarity=similarity))
    return found


def candidate_of(session: Session, oracle_id: str, lang: str) -> Candidate | None:
    """A card found by name alone, in its newest printing of that language (else its newest), with no image similarity."""
    card = session.get(Card, oracle_id)
    if card is None:
        return None
    printing = session.scalar(select(Printing).where(Printing.oracle_id == oracle_id)
                              .order_by((Printing.lang != lang), Printing.released_at.desc().nulls_last()).limit(1))
    return _as_candidate(printing, card, 0.0) if printing is not None else None
