import json
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select

from db.cards import Card, CardTag, Printing, SyncRun
from recognition.index import indexed_printings
from services.jobs import JobKind, JobRunner, RunStatus
from web.auth import AdminUser, DatabaseSession

router = APIRouter(prefix="/admin/card-data", tags=["admin"])


class RunView(BaseModel):
    """A job run: counts of what it imported when it succeeded, the error when it failed."""

    status: str
    started_at: datetime
    finished_at: datetime | None
    counts: dict[str, int] | None
    error: str | None

    @classmethod
    def of(cls, run: SyncRun) -> "RunView":
        counts, error = None, None
        if run.status == RunStatus.SUCCEEDED:
            try:
                counts = json.loads(run.detail)
            except ValueError:
                counts = None
        elif run.status == RunStatus.FAILED:
            error = run.detail
        return cls(status=run.status, started_at=run.started_at, finished_at=run.finished_at, counts=counts,
                   error=error)


class JobView(BaseModel):
    kind: JobKind
    running: bool
    last_run: RunView | None
    last_success: datetime | None


class CardDataStatus(BaseModel):
    """How much card data there is and what its jobs did last."""

    cards: int
    printings: int
    tagged_cards: int
    indexed_printings: int
    jobs: list[JobView]


def _runner(request: Request) -> JobRunner:
    return request.app.state.job_runner


@router.get("")
def card_data_status(request: Request, _: AdminUser, session: DatabaseSession) -> CardDataStatus:
    """Counts and the last run of each card data job."""
    runner = _runner(request)
    jobs = []
    for kind in JobKind:
        last = session.scalar(select(SyncRun).where(SyncRun.kind == kind).order_by(SyncRun.started_at.desc()).limit(1))
        jobs.append(JobView(
            kind=kind, running=runner.is_running(kind), last_success=runner.last_success(kind),
            last_run=RunView.of(last) if last else None,
        ))
    return CardDataStatus(
        cards=session.scalar(select(func.count()).select_from(Card)),
        printings=session.scalar(select(func.count()).select_from(Printing)),
        tagged_cards=session.scalar(select(func.count(func.distinct(CardTag.oracle_id)))),
        indexed_printings=indexed_printings(session, request.app.state.embedder.name),
        jobs=jobs,
    )


@router.post("/{kind}", status_code=202)
def start_job(kind: JobKind, request: Request, _: AdminUser) -> None:
    """Starts a card data job now; 409 while any job runs, and tags and images need imported cards first."""
    runner = _runner(request)
    if kind != JobKind.CARDS and runner.last_success(JobKind.CARDS) is None:
        raise HTTPException(status_code=409, detail="cardData.cardsFirst")
    if not runner.start(kind):
        raise HTTPException(status_code=409, detail="cardData.running" if runner.is_running(kind) else "cardData.busy")
