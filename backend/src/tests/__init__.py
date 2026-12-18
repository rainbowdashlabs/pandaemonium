"""
Backend tests. They run against their own database, `pandaemonium_test` in the development container,
which every test run rebuilds from the migrations; `TEST_DATABASE_URL` points elsewhere.
The card data jobs never start by themselves in tests.
"""
import os

os.environ["CARD_SYNC_HOURS"] = "0"
os.environ["TAG_SYNC_HOURS"] = "0"
os.environ["IMAGE_SYNC_HOURS"] = "0"
os.environ["TEXT_SYNC_HOURS"] = "0"

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://pandaemonium:pandaemonium@localhost:5433/pandaemonium_test")
