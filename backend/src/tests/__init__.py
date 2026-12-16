"""
Backend tests. They run against their own database, `pandaemonium_test` in the development container,
which every test run rebuilds from the migrations; `TEST_DATABASE_URL` points elsewhere.
"""
import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://pandaemonium:pandaemonium@localhost:5433/pandaemonium_test")
