import os
import tempfile
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from db.captures import ScanCapture
from db.cards import Card, Printing
from db.engine import SessionFactory
from services.capture_export import write_export
from services.captures import (PICKED, OUTCOMES, CaptureRejected, delete_captures, label_capture, more_candidates,
                               own_capture, supersede_capture, used_bytes)
from services.collection import CollectionRejected
from services.decks import DeckRejected
from services.ids import as_uuid
from services.rescan import DIFFERS, RescanProgress, Rescans, accuracy, apply_rescan, ignore_rescan, rescan_user
from web.auth import AdminUser, CurrentUser, DatabaseSession
from web.cards import CardSummary
from web.recognition import name_check
from web.scan import candidate_view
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
    rescan_card: CardSummary | None = None
    rescan_margin: float | None = None
    rescan_state: str | None = None


class CapturePage(BaseModel):
    total: int
    used_bytes: int | None
    captures: list[CaptureView]


def _rejected(rejected: CaptureRejected) -> HTTPException:
    return HTTPException(status_code=404 if str(rejected).endswith("notFound") else 409, detail=str(rejected))


def capture_view(capture: ScanCapture, card: Card | None, printing: Printing | None,
                 rescan_card: Card | None = None) -> CaptureView:
    return CaptureView(rescan_card=CardSummary.of(rescan_card) if rescan_card else None,
                       rescan_margin=capture.rescan_margin, rescan_state=capture.rescan_state,id=capture.id, captured_at=capture.captured_at, outcome=capture.outcome,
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
        rescan: Annotated[str | None, Query(pattern="^(same|differs|applied|ignored)$")] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 60,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> CapturePage:
    """
    The user's kept scans, newest first, optionally of one card, one outcome or one rescan result
    (`differs` lists those a rescan sees differently, with what it sees); the first page also
    gives the space their images take (it is counted from the files, so only once per listing).
    """
    conditions = [ScanCapture.user_id == user.id]
    if oracle_id:
        conditions.append(ScanCapture.oracle_id == (as_uuid(oracle_id) or "00000000-0000-0000-0000-000000000000"))
    if outcome:
        if outcome not in OUTCOMES:
            raise HTTPException(status_code=422, detail="capture.outcome")
        conditions.append(ScanCapture.outcome == outcome)
    if rescan:
        conditions.append(ScanCapture.rescan_state == rescan)
    total = session.scalar(select(func.count()).select_from(ScanCapture).where(*conditions))
    rescanned = aliased(Card)
    rows = session.execute(
        select(ScanCapture, Card, Printing, rescanned).where(*conditions)
        .outerjoin(Card, Card.oracle_id == ScanCapture.oracle_id)
        .outerjoin(Printing, Printing.scryfall_id == ScanCapture.printing_id)
        .outerjoin(rescanned, rescanned.oracle_id == ScanCapture.rescan_oracle_id)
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


RESCANS = Rescans()


class RescanStatus(BaseModel):
    running: bool
    done: int
    total: int
    finished_at: datetime | None
    error: str | None
    differs: int
    hits: int
    picks: int


@router.get("/captures/rescan")
def rescan_status(user: CurrentUser, session: DatabaseSession) -> RescanStatus:
    """
    How the user's rescan stands, how many scans it sees differently, and how often the current
    recognition picks the card a person chose in the review list (hits of picks).
    """
    progress = RESCANS.progress.get(user.id) or RescanProgress()
    differs = session.scalar(select(func.count()).select_from(ScanCapture).where(
        ScanCapture.user_id == user.id, ScanCapture.rescan_state == DIFFERS)) or 0
    hits, picks = accuracy(session, user.id)
    return RescanStatus(running=progress.running, done=progress.done, total=progress.total,
                        finished_at=progress.finished_at, error=progress.error, differs=differs, hits=hits, picks=picks)


@router.post("/captures/rescan", status_code=202)
def start_rescan(request: Request, user: CurrentUser) -> None:
    """
    Recognises all of the user's kept scans again in the background (see `rescan_user`); 409 while
    one runs, the user's own or an admin's over all users, which covers the user's scans too.
    """
    everyone = RESCANS.progress.get(None)
    if everyone is not None and everyone.running:
        raise HTTPException(status_code=409, detail="capture.rescanRunning")
    embedder = request.app.state.embedder
    names = name_check(request.app.state)
    started = RESCANS.start(user.id, lambda progress: rescan_user(
        SessionFactory, settings.captures_dir, embedder, names, user.id, settings.recognition_min_margin, progress))
    if not started:
        raise HTTPException(status_code=409, detail="capture.rescanRunning")


@router.post("/captures/{capture_id}/apply")
def apply(capture_id: str, user: CurrentUser, session: DatabaseSession) -> CaptureView:
    """Books the card a rescan sees in place of the one booked back then (see `apply_rescan`)."""
    try:
        capture = apply_rescan(session, user.id, capture_id)
    except (CaptureRejected, CollectionRejected, DeckRejected) as rejected:
        raise _rejected(rejected)
    session.flush()
    return capture_view(capture, session.get(Card, capture.oracle_id) if capture.oracle_id else None,
                        session.get(Printing, capture.printing_id) if capture.printing_id else None,
                        session.get(Card, capture.rescan_oracle_id) if capture.rescan_oracle_id else None)


@router.post("/captures/{capture_id}/ignore", status_code=204)
def ignore(capture_id: str, user: CurrentUser, session: DatabaseSession) -> None:
    """Leaves a scan as booked although a rescan sees it differently."""
    try:
        ignore_rescan(session, user.id, capture_id)
    except CaptureRejected as rejected:
        raise _rejected(rejected)


class AppliedCount(BaseModel):
    applied: int


@router.post("/captures/apply-certain")
def apply_certain(user: CurrentUser, session: DatabaseSession) -> AppliedCount:
    """
    Applies every differing rescan the recognition is certain of and whose scan is still linked to
    its entry; cards a person picked in the review list are left alone.
    """
    ids = session.scalars(select(ScanCapture.id).where(
        ScanCapture.user_id == user.id, ScanCapture.rescan_state == DIFFERS, ScanCapture.entry_id.is_not(None),
        ScanCapture.outcome != PICKED, ScanCapture.rescan_margin >= settings.recognition_min_margin)).all()
    applied = 0
    for capture_id in ids:
        try:
            with session.begin_nested():
                apply_rescan(session, user.id, capture_id)
            applied += 1
        except (CaptureRejected, CollectionRejected, DeckRejected):
            continue
    return AppliedCount(applied=applied)


class AllRescanStatus(BaseModel):
    running: bool
    done: int
    total: int
    finished_at: datetime | None
    error: str | None


@router.get("/admin/captures/rescan")
def all_rescan_status(_: AdminUser) -> AllRescanStatus:
    """How the admin's rescan of all users' scans stands."""
    progress = RESCANS.progress.get(None) or RescanProgress()
    return AllRescanStatus(running=progress.running, done=progress.done, total=progress.total,
                           finished_at=progress.finished_at, error=progress.error)


@router.post("/admin/captures/rescan", status_code=202)
def start_all_rescan(request: Request, _: AdminUser) -> None:
    """
    Recognises the kept scans of all users again in the background; each user then sees the
    differences on their own Scans page and decides there, since only they rebook their collection.
    409 while it runs.
    """
    embedder = request.app.state.embedder
    names = name_check(request.app.state)
    started = RESCANS.start(None, lambda progress: rescan_user(
        SessionFactory, settings.captures_dir, embedder, names, None, settings.recognition_min_margin, progress))
    if not started:
        raise HTTPException(status_code=409, detail="capture.rescanRunning")


class MoreCandidates(BaseModel):
    """The cards already offered for a review, and how many more to find."""

    exclude: Annotated[list[Annotated[str, Field(max_length=40)]], Field(max_length=60)] = []
    limit: Annotated[int, Field(ge=1, le=12)] = 6


@router.post("/captures/{capture_id}/candidates")
def candidates(capture_id: str, more: MoreCandidates, request: Request, user: CurrentUser,
               session: DatabaseSession) -> list[dict]:
    """
    The next most similar cards for an open review, beyond the ones already offered, so a card the
    first suggestions missed can still be picked, each marked `by_name` when its name matched the
    read name rather than its image; refused once the review is answered.
    """
    try:
        found = more_candidates(session, request.app.state.embedder, settings.captures_dir, user.id, capture_id,
                                more.exclude, more.limit, settings.ocr_min_similarity)
    except CaptureRejected as rejected:
        raise _rejected(rejected)
    return [candidate_view(candidate) | {"by_name": by_name} for candidate, by_name in found]
