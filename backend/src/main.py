import contextlib
import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.middleware.cors import CORSMiddleware

from db.engine import SessionFactory, engine
from db.migrate import upgrade
from services.sessions import delete_expired
from web.app import router
from web.bootstrap import create_first_admin
from web.csrf import RequireAppHeader
from web.logformat import configure_logging
from web.settings import settings
from web.static import STATIC, mount_frontend

configure_logging()
logger = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    """Migrates the database to the newest schema, creates the first admin if needed and drops expired sessions."""
    upgrade(settings.database_url)
    with SessionFactory.begin() as session:
        create_first_admin(session)
        delete_expired(session)
    yield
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
