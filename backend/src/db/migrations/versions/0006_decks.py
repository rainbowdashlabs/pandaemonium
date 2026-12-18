"""Decks and their cards

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deck",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("format", sa.String(32), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("mechanics", postgresql.ARRAY(sa.String(48)), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_deck_user_id", "deck", ["user_id"])
    op.create_table(
        "deck_card",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("deck_id", sa.Integer(), sa.ForeignKey("deck.id", ondelete="CASCADE"), nullable=False),
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), sa.ForeignKey("card.oracle_id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("board", sa.String(16), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.UniqueConstraint("deck_id", "oracle_id", "board", name="uq_deck_card_deck_id"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint("board IN ('commander', 'main', 'side', 'maybe')", name="board"),
    )
    op.create_index("ix_deck_card_oracle_id", "deck_card", ["oracle_id"])


def downgrade() -> None:
    op.drop_table("deck_card")
    op.drop_table("deck")
