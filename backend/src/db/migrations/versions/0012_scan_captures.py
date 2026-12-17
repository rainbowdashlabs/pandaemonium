"""Scan decisions kept with their card image

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scan_capture",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), sa.ForeignKey("card.oracle_id", ondelete="SET NULL"), nullable=True),
        sa.Column("printing_id", sa.Uuid(as_uuid=False), sa.ForeignKey("printing.scryfall_id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("foil", sa.Boolean(), nullable=False),
        sa.Column("similarity", sa.Float(), nullable=True),
        sa.Column("margin", sa.Float(), nullable=True),
        sa.Column("read_name", sa.Text(), nullable=True),
        sa.Column("read_confidence", sa.Float(), nullable=True),
        sa.Column("name_similarity", sa.Float(), nullable=True),
        sa.Column("candidates", JSONB(), nullable=False),
        sa.Column("template", sa.String(16), nullable=True),
        sa.Column("slot", sa.Integer(), nullable=True),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("entry_id", sa.Integer(), sa.ForeignKey("collection_entry.id", ondelete="SET NULL"), nullable=True),
        sa.Column("deck_id", sa.Integer(), sa.ForeignKey("deck.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rescan_oracle_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("rescan_printing_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("rescan_margin", sa.Float(), nullable=True),
        sa.Column("rescan_state", sa.String(16), nullable=True),
        sa.Column("rescanned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_scan_capture_user_id_captured_at", "scan_capture", ["user_id", "captured_at"])
    op.create_index("ix_scan_capture_entry_id", "scan_capture", ["entry_id"])


def downgrade() -> None:
    op.drop_table("scan_capture")
