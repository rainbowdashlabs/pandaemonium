import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlalchemy import text

from db.engine import SessionFactory, engine
from db.migrate import upgrade
from web.settings import settings

_migrated = False


def _migrate_once() -> None:
    """
    Drops everything in the test database and migrates it from scratch, once per test run. Refuses
    any database whose name does not end in `_test`, so a mistyped URL cannot wipe real data.
    """
    global _migrated
    if _migrated:
        return
    if not engine.url.database or not engine.url.database.endswith("_test"):
        raise RuntimeError(f"Refusing to wipe {engine.url.database!r}: test databases end in _test")
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    upgrade(settings.database_url)
    _migrated = True


def truncate_all() -> None:
    """Empties every table except Alembic's own."""
    with engine.begin() as connection:
        tables = connection.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
        )).scalars().all()
        if tables:
            connection.execute(text(f"TRUNCATE {', '.join(f'"{t}"' for t in tables)} RESTART IDENTITY CASCADE"))


class DatabaseTestCase(unittest.TestCase):
    """
    A test on a freshly migrated database whose tables are empty at the start of every test, with
    a data folder of its own (scan captures and the like never reach the real one).
    """

    @classmethod
    def setUpClass(cls):
        _migrate_once()

    def setUp(self):
        truncate_all()
        self.session = SessionFactory()
        self._data = tempfile.TemporaryDirectory()
        self._data_dir = mock.patch.object(settings, "data_dir", Path(self._data.name))
        self._data_dir.start()

    def tearDown(self):
        self.session.close()
        self._data_dir.stop()
        self._data.cleanup()
