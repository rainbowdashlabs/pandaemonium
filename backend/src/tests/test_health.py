from sqlalchemy import text

import main
from tests.auth_client import AppClient
from tests.database import DatabaseTestCase


class HealthTest(DatabaseTestCase):
    def test_health_reports_ok_with_a_reachable_database(self):
        with AppClient(main.app) as client:
            response = client.get("/api/health")
        self.assertEqual(200, response.status_code)
        self.assertEqual({"status": "ok"}, response.json())

    def test_migrations_enable_pgvector(self):
        extension = self.session.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'")).scalar()
        self.assertEqual("vector", extension)
