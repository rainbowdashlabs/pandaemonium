"""Phone pairings kept across restarts

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scan_pairing",
        sa.Column("token", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("phone_seen", sa.Boolean(), nullable=False),
        sa.Column("phone_left_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("location_id", sa.Integer(), sa.ForeignKey("location.id", ondelete="SET NULL"), nullable=True),
        sa.Column("deck_id", sa.Integer(), sa.ForeignKey("deck.id", ondelete="SET NULL"), nullable=True),
        sa.Column("keep_printing", sa.Boolean(), nullable=False),
        sa.Column("from_stock", sa.Boolean(), nullable=False),
        sa.Column("foil", sa.Boolean(), nullable=False),
        sa.Column("session_hash", sa.Text(), nullable=True),
    )
    op.create_index("ix_scan_pairing_user_id", "scan_pairing", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_scan_pairing_user_id", table_name="scan_pairing")
    op.drop_table("scan_pairing")
