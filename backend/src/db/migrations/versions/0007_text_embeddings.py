"""Text embeddings of cards for the deck builder

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "card_text_embedding",
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), sa.ForeignKey("card.oracle_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("card_text_embedding")
