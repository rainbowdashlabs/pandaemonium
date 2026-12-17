"""Embeddings of the artwork of basic land printings

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "printing_art_embedding",
        sa.Column("scryfall_id", sa.Uuid(as_uuid=False), sa.ForeignKey("printing.scryfall_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("image_url", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(512), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("printing_art_embedding")
