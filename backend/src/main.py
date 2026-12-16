import contextlib
import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.middleware.cors import CORSMiddleware

from db.engine import engine
from db.migrate import upgrade
from web.app import router
from web.logformat import configure_logging
from web.settings import settings
from web.static import STATIC, mount_frontend

configure_logging()
logger = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    """Migrates the database to the newest schema before the first request."""
    upgrade(settings.database_url)
    yield
    engine.dispose()


app = FastAPI(title="Decksmith", lifespan=lifespan)

if settings.origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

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
