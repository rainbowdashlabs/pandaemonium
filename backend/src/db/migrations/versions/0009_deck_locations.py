"""A location of its own per deck, where its cards lie

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("deck", sa.Column("location_id", sa.Integer(),
                                    sa.ForeignKey("location.id", ondelete="SET NULL"), nullable=True))


def downgrade() -> None:
    op.drop_column("deck", "location_id")
