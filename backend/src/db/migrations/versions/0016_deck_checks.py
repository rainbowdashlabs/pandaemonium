"""Checks of physical decks against their lists

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deck_check",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("deck_id", sa.Integer(), sa.ForeignKey("deck.id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("include_side", sa.Boolean(), nullable=False),
        sa.Column("missing", sa.Integer(), nullable=True),
        sa.Column("extra", sa.Integer(), nullable=True),
    )
    op.create_index("ix_deck_check_deck_id", "deck_check", ["deck_id"])
    op.create_index("uq_deck_check_running", "deck_check", ["deck_id"], unique=True,
                    postgresql_where=sa.text("finished_at IS NULL"))
    op.create_table(
        "deck_check_line",
        sa.Column("check_id", sa.Integer(), sa.ForeignKey("deck_check.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), sa.ForeignKey("card.oracle_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("scanned", sa.Integer(), nullable=False),
        sa.Column("printing_id", sa.Uuid(as_uuid=False), sa.ForeignKey("printing.scryfall_id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("accepted", sa.Boolean(), nullable=False),
    )
    op.add_column("scan_pairing", sa.Column("check_id", sa.Integer(),
                                            sa.ForeignKey("deck_check.id", ondelete="SET NULL"), nullable=True))


def downgrade() -> None:
    op.drop_column("scan_pairing", "check_id")
    op.drop_table("deck_check_line")
    op.drop_index("uq_deck_check_running", table_name="deck_check")
    op.drop_index("ix_deck_check_deck_id", table_name="deck_check")
    op.drop_table("deck_check")
