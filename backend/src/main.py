import asyncio
import contextlib
import logging
import threading
from datetime import timedelta

import httpx

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.middleware.cors import CORSMiddleware

from db.cards import EMBEDDING_DIMENSIONS, TEXT_EMBEDDING_DIMENSIONS
from db.engine import SessionFactory, engine
from db.migrate import upgrade
from recognition.embedding import FastEmbedder
from recognition.ocr import NameReader
from services.combos import ComboFinder
from recognition.index import build_art_index, build_index
from services.card_data import sync_cards
from services.jobs import JobKind, JobRunner
from services.scryfall import Scryfall
from services.sessions import delete_expired
from services.tag_sync import sync_tags
from services.text_index import FastTextEmbedder, build_text_index
from web.app import router
from web.pairing import PAIRINGS
from web.bootstrap import create_first_admin
from web.csrf import RequireAppHeader
from web.logformat import configure_logging
from web.settings import settings
from web.static import STATIC, mount_frontend

configure_logging()
logger = logging.getLogger(__name__)


def job_intervals() -> dict[JobKind, timedelta]:
    """How often each card data job runs by itself; zero hours switch it off."""
    return {JobKind.CARDS: timedelta(hours=settings.card_sync_hours),
            JobKind.TAGS: timedelta(hours=settings.tag_sync_hours),
            JobKind.IMAGES: timedelta(hours=settings.image_sync_hours),
            JobKind.TEXTS: timedelta(hours=settings.text_sync_hours)}


def _load_model(embedder: FastEmbedder) -> None:
    """Downloads and loads the recognition model in the background; a failure is logged, and the first use tries again."""
    try:
        embedder.load()
    except Exception:
        logger.exception("Loading the recognition model %s failed", embedder.name)


async def _run_due_jobs(runner: JobRunner) -> None:
    """Starts due card data jobs now and then once per check interval; a failed check is logged and retried."""
    while True:
        try:
            await asyncio.to_thread(runner.start_due, job_intervals())
        except Exception:
            logger.exception("Checking for due card data jobs failed")
        await asyncio.sleep(settings.job_check_seconds)


@contextlib.asynccontextmanager
async def lifespan(application: FastAPI):
    """
    Migrates the database to the newest schema, creates the first admin if needed, drops expired
    sessions and keeps the card data current in the background.
    """
    upgrade(settings.database_url)
    with SessionFactory.begin() as session:
        create_first_admin(session)
        delete_expired(session)
    client = httpx.Client(timeout=httpx.Timeout(30), follow_redirects=True)
    scryfall = Scryfall(client)
    embedder = FastEmbedder(settings.embedding_model, settings.model_dir, EMBEDDING_DIMENSIONS)
    application.state.embedder = embedder
    application.state.combo_finder = ComboFinder(client) if settings.combos_enabled else None
    application.state.name_reader = NameReader(settings.model_dir / "rapidocr") if settings.ocr_enabled else None
    if application.state.name_reader is not None:
        application.state.name_reader.start()
    text_embedder = FastTextEmbedder(settings.text_embedding_model, settings.model_dir, TEXT_EMBEDDING_DIMENSIONS)
    application.state.text_embedder = text_embedder
    threading.Thread(target=_load_model, args=(embedder,), name="model-load", daemon=True).start()
    runner = JobRunner(SessionFactory, {
        JobKind.CARDS: lambda: sync_cards(SessionFactory, scryfall, settings.card_data_dir, settings.languages),
        JobKind.TAGS: lambda: sync_tags(SessionFactory, scryfall),
        JobKind.IMAGES: lambda: build_index(SessionFactory, client, embedder) | build_art_index(SessionFactory, client, embedder),
        JobKind.TEXTS: lambda: build_text_index(SessionFactory, text_embedder),
    })
    runner.recover()
    application.state.job_runner = runner
    checker = asyncio.create_task(_run_due_jobs(runner))
    yield
    PAIRINGS.end_all()
    checker.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await checker
    client.close()
    engine.dispose()


app = FastAPI(title="Pandaemonium", lifespan=lifespan)

if settings.origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.add_middleware(RequireAppHeader)
app.include_router(router)


@app.get("/api/health", response_model=None)
def health() -> dict | JSONResponse:
    """Reports whether the database answers; 503 if it does not."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError:
        logger.warning("Health check: the database does not answer")
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return {"status": "ok"}


mount_frontend(app, STATIC)
