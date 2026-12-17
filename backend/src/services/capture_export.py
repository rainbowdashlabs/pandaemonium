import csv
import io
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import IO

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.captures import ScanCapture
from db.cards import Card, Printing
from services.captures import COUNTED, DISMISSED, PICKED

UNKNOWN_FOLDER = "_unbekannt"
FORMULA_STARTS = ("=", "+", "-", "@")
UNSAFE = re.compile(r'[\\/:*?"<>|]+')


def cell(value) -> str:
    """A CSV cell that spreadsheets show as text: values starting like a formula get a leading apostrophe."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in FORMULA_STARTS else text


def file_name(card_name: str) -> str:
    """A card's name as a file name: the front face of a double-faced card, without characters file systems refuse."""
    return UNSAFE.sub(" ", card_name.split(" // ")[0]).strip() or "Karte"


def write_export(session: Session, root: Path, user_id: int, target: IO[bytes]) -> int:
    """
    Writes the user's labelled scans as a ZIP into `target`: counted and picked scans named after
    their card (`Island.jpg`, `Island (2).jpg`, …, as `evaluate-recognition` reads them), dismissed
    scans under UNKNOWN_FOLDER, and `scans.csv` with each image's card, printing, outcome and the
    recognition's confidence. Open and superseded reviews carry no label and are left out, as are
    images missing on disk. Returns how many images went in.
    """
    rows = session.execute(
        select(ScanCapture, Card, Printing).where(ScanCapture.user_id == user_id,
                                                  ScanCapture.outcome.in_((COUNTED, PICKED, DISMISSED)))
        .outerjoin(Card, Card.oracle_id == ScanCapture.oracle_id)
        .outerjoin(Printing, Printing.scryfall_id == ScanCapture.printing_id)
        .order_by(ScanCapture.captured_at, ScanCapture.id)).all()
    used: Counter[str] = Counter()
    manifest = io.StringIO()
    writer = csv.writer(manifest)
    writer.writerow(["file", "card", "oracle_id", "set", "number", "lang", "foil", "outcome", "similarity", "margin",
                     "read_name", "read_confidence", "name_similarity", "captured_at"])
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        for capture, card, printing in rows:
            source = root / capture.path
            if not source.is_file():
                continue
            if capture.outcome == DISMISSED or card is None:
                base = f"{UNKNOWN_FOLDER}/{capture.id}"
            else:
                base = file_name(card.name)
            used[base] += 1
            name = f"{base}.jpg" if used[base] == 1 else f"{base} ({used[base]}).jpg"
            archive.write(source, name)
            writer.writerow([cell(value) for value in (
                name, card.name if card else None, capture.oracle_id, printing.set_code if printing else None,
                printing.collector_number if printing else None, printing.lang if printing else None, capture.foil,
                capture.outcome, capture.similarity, capture.margin, capture.read_name, capture.read_confidence,
                capture.name_similarity, capture.captured_at.isoformat())])
            count += 1
        archive.writestr("scans.csv", manifest.getvalue())
    return count
