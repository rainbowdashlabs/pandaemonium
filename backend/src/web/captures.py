import os
import tempfile
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask
from sqlalchemy import func, select

from db.captures import ScanCapture
from db.cards import Card, Printing
from services.capture_export import write_export
from services.captures import (OUTCOMES, CaptureRejected, delete_captures, label_capture, own_capture, supersede_capture,
                               used_bytes)
from services.ids import as_uuid
from web.auth import CurrentUser, DatabaseSession
from web.cards import CardSummary
from web.settings import settings

router = APIRouter(tags=["captures"])


class CaptureView(BaseModel):
    """A kept scan decision: when, how it ended, the card and printing, and how sure the recognition was."""

    id: str
    captured_at: datetime
    outcome: str
    card: CardSummary | None
    set_code: str | None
    foil: bool
    similarity: float | None
    margin: float | None
    read_name: str | None
    read_confidence: float | None
    name_similarity: float | None
    candidates: list[dict]
    entry_id: int | None
    deck_id: int | None


class CapturePage(BaseModel):
    total: int
    used_bytes: int | None
    captures: list[CaptureView]


def _rejected(rejected: CaptureRejected) -> HTTPException:
    return HTTPException(status_code=404 if str(rejected).endswith("notFound") else 409, detail=str(rejected))


def capture_view(capture: ScanCapture, card: Card | None, printing: Printing | None) -> CaptureView:
    return CaptureView(id=capture.id, captured_at=capture.captured_at, outcome=capture.outcome,
                       card=CardSummary.of(card) if card else None, set_code=printing.set_code if printing else None,
                       foil=capture.foil, similarity=capture.similarity, margin=capture.margin,
                       read_name=capture.read_name, read_confidence=capture.read_confidence,
                       name_similarity=capture.name_similarity, candidates=capture.candidates,
                       entry_id=capture.entry_id, deck_id=capture.deck_id)


@router.get("/captures")
def list_captures(
        user: CurrentUser, session: DatabaseSession,
        oracle_id: Annotated[str | None, Query(max_length=40)] = None,
        outcome: Annotated[str | None, Query(max_length=16)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 60,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> CapturePage:
    """
    The user's kept scans, newest first, optionally of one card or one outcome; the first page also
    gives the space their images take (it is counted from the files, so only once per listing).
    """
    conditions = [ScanCapture.user_id == user.id]
    if oracle_id:
        conditions.append(ScanCapture.oracle_id == (as_uuid(oracle_id) or "00000000-0000-0000-0000-000000000000"))
    if outcome:
        if outcome not in OUTCOMES:
            raise HTTPException(status_code=422, detail="capture.outcome")
        conditions.append(ScanCapture.outcome == outcome)
    total = session.scalar(select(func.count()).select_from(ScanCapture).where(*conditions))
    rows = session.execute(
        select(ScanCapture, Card, Printing).where(*conditions)
        .outerjoin(Card, Card.oracle_id == ScanCapture.oracle_id)
        .outerjoin(Printing, Printing.scryfall_id == ScanCapture.printing_id)
        .order_by(ScanCapture.captured_at.desc(), ScanCapture.id).limit(limit).offset(offset)).all()
    return CapturePage(total=total, used_bytes=used_bytes(settings.captures_dir, user.id) if offset == 0 else None,
                       captures=[capture_view(*row) for row in rows])


@router.get("/captures/export")
def export_captures(user: CurrentUser, session: DatabaseSession) -> FileResponse:
    """
    The user's labelled scans as a ZIP: images named after their card (dismissed ones under
    `_unbekannt/`) and `scans.csv` with card, printing, outcome and confidence (see `write_export`).
    The archive is built in a temporary file, removed after sending.
    """
    handle, name = tempfile.mkstemp(suffix=".zip")
    try:
        with os.fdopen(handle, "wb") as target:
            write_export(session, settings.captures_dir, user.id, target)
    except BaseException:
        os.unlink(name)
        raise
    return FileResponse(name, media_type="application/zip", filename="pandaemonium-scans.zip",
                        background=BackgroundTask(os.unlink, name))


@router.get("/captures/{capture_id}/image")
def capture_image(capture_id: str, user: CurrentUser, session: DatabaseSession) -> FileResponse:
    """The card image of one of the user's kept scans."""
    try:
        capture = own_capture(session, user.id, capture_id)
    except CaptureRejected as rejected:
        raise _rejected(rejected)
    path = settings.captures_dir / capture.path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="capture.notFound")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/captures/{capture_id}", status_code=204)
def delete_capture(capture_id: str, user: CurrentUser, session: DatabaseSession) -> None:
    """Deletes one of the user's kept scans with its image; the collection stays as it is."""
    try:
        capture = own_capture(session, user.id, capture_id)
    except CaptureRejected as rejected:
        raise _rejected(rejected)
    delete_captures(session, settings.captures_dir, [capture])


class DeletedCount(BaseModel):
    deleted: int


@router.delete("/captures")
def delete_old_captures(before: datetime, user: CurrentUser, session: DatabaseSession) -> DeletedCount:
    """Deletes the user's kept scans taken before the given time, with their images."""
    captures = session.scalars(select(ScanCapture).where(ScanCapture.user_id == user.id,
                                                         ScanCapture.captured_at < before)).all()
    return DeletedCount(deleted=delete_captures(session, settings.captures_dir, list(captures)))


@router.post("/captures/{capture_id}/supersede", status_code=204)
def supersede(capture_id: str, user: CurrentUser, session: DatabaseSession) -> None:
    """Marks an open review as replaced by a newer suggestion for the same card on the scan page."""
    try:
        supersede_capture(session, user.id, capture_id)
    except CaptureRejected as rejected:
        raise _rejected(rejected)


@router.post("/captures/{capture_id}/dismiss", status_code=204)
def dismiss_capture(capture_id: str, user: CurrentUser, session: DatabaseSession) -> None:
    """Answers an open review of a scan with "none of these": the capture is kept, labelled as dismissed."""
    try:
        label_capture(session, user.id, capture_id, None)
    except CaptureRejected as rejected:
        raise _rejected(rejected)
