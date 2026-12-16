import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from db.cards import SyncRun

logger = logging.getLogger(__name__)


class JobKind(StrEnum):
    """
    The card data jobs: the bulk import of cards and printings, the tag searches, the image index
    for recognition and the text index for the deck builder.
    """

    CARDS = "cards"
    TAGS = "tags"
    IMAGES = "images"
    TEXTS = "texts"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class JobRunner:
    """
    Runs card data jobs in background threads, at most one per kind, and records every run in
    `sync_run`: a successful one with the counts its job returns as JSON in `detail`, a failed one
    with the error. A run still marked running from before a restart is marked failed on start.
    """

    def __init__(self, session_factory: sessionmaker[Session], jobs: dict[JobKind, Callable[[], dict[str, int]]]):
        self._sessions = session_factory
        self._jobs = jobs
        self._threads: dict[JobKind, threading.Thread] = {}
        self._lock = threading.Lock()

    def recover(self) -> None:
        """Marks runs interrupted by a restart as failed."""
        with self._sessions.begin() as session:
            session.execute(update(SyncRun).where(SyncRun.status == RunStatus.RUNNING).values(
                status=RunStatus.FAILED, finished_at=datetime.now(UTC), detail="Interrupted by a restart"))

    def is_running(self, kind: JobKind) -> bool:
        thread = self._threads.get(kind)
        return thread is not None and thread.is_alive()

    def busy(self) -> bool:
        """Whether any job is running."""
        return any(self.is_running(kind) for kind in JobKind)

    def start(self, kind: JobKind) -> bool:
        """
        Starts the job unless any job is running, since a card import deletes cards a tag run may be
        tagging; returns whether it started.
        """
        with self._lock:
            if self.busy():
                return False
            with self._sessions.begin() as session:
                run = SyncRun(kind=kind, status=RunStatus.RUNNING, started_at=datetime.now(UTC), detail="")
                session.add(run)
                session.flush()
                run_id = run.id
            thread = threading.Thread(target=self._run, args=(kind, run_id), name=f"job-{kind}", daemon=True)
            self._threads[kind] = thread
            thread.start()
            return True

    def join(self, kind: JobKind, timeout: float | None = None) -> None:
        """Waits for a running job, for tests and shutdown."""
        thread = self._threads.get(kind)
        if thread is not None:
            thread.join(timeout)

    def _run(self, kind: JobKind, run_id: int) -> None:
        try:
            counts = self._jobs[kind]()
            detail = json.dumps(counts)
            status = RunStatus.SUCCEEDED
            logger.info("Job %s succeeded: %s", kind, detail)
        except Exception as error:
            logger.exception("Job %s failed", kind)
            detail = f"{type(error).__name__}: {error}"[:2000]
            status = RunStatus.FAILED
        with self._sessions.begin() as session:
            session.execute(update(SyncRun).where(SyncRun.id == run_id).values(
                status=status, finished_at=datetime.now(UTC), detail=detail))

    def last_success(self, kind: JobKind) -> datetime | None:
        """When the newest successful run of the kind started."""
        with self._sessions() as session:
            return session.scalar(select(SyncRun.started_at).where(
                SyncRun.kind == kind, SyncRun.status == RunStatus.SUCCEEDED).order_by(SyncRun.started_at.desc()).limit(1))

    def start_due(self, intervals: dict[JobKind, timedelta]) -> list[JobKind]:
        """
        Starts every job whose last success is older than its interval; an interval of zero disables
        it. Tags, images and texts wait for the first successful card import, since they only work on known
        cards; at most one job starts, since jobs never run at the same time.
        """
        started = []
        now = datetime.now(UTC)
        cards_imported = self.last_success(JobKind.CARDS) is not None
        for kind, interval in intervals.items():
            if not interval:
                continue
            if kind != JobKind.CARDS and not cards_imported:
                continue
            last = self.last_success(kind)
            if (last is None or now - last >= interval) and self.start(kind):
                started.append(kind)
        return started
