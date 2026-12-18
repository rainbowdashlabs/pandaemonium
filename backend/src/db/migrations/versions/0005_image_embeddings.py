"""Image embeddings of printings for card recognition

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "printing_embedding",
        sa.Column("scryfall_id", sa.Uuid(as_uuid=False), sa.ForeignKey("printing.scryfall_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("image_url", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(512), nullable=False),
    )
    op.create_index("ix_printing_embedding_embedding", "printing_embedding", ["embedding"], postgresql_using="hnsw",
                    postgresql_ops={"embedding": "vector_cosine_ops"})


def downgrade() -> None:
    op.drop_table("printing_embedding")
