from alembic import context
from sqlalchemy import create_engine

import db.tables
from db.model import Base

config = context.config


def run_migrations() -> None:
    """Runs the migrations online against the configured database."""
    engine = create_engine(config.get_main_option("sqlalchemy.url"))
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
