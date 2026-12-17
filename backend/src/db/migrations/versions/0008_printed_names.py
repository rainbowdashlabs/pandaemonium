"""Printed names of printings in other languages

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("printing", sa.Column("printed_name", sa.Text(), nullable=True))
    op.create_index("ix_printing_printed_name_trgm", "printing", ["printed_name"], postgresql_using="gin",
                    postgresql_ops={"printed_name": "gin_trgm_ops"})


def downgrade() -> None:
    op.drop_index("ix_printing_printed_name_trgm", table_name="printing")
    op.drop_column("printing", "printed_name")
