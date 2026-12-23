"""Bin plans of the card sorter, and the rarity and finishes of printings

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-23
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("printing", sa.Column("rarity", sa.String(16), nullable=True))
    op.add_column("printing", sa.Column("finishes", postgresql.ARRAY(sa.String(16)), nullable=False,
                                        server_default="{}"))
    op.create_table(
        "sort_plan",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sort_plan_user_id", "sort_plan", ["user_id"])
    op.create_table(
        "sort_plan_bin",
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("sort_plan.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("bin", sa.Integer(), primary_key=True),
        sa.Column("label", sa.String(80), nullable=False, server_default=""),
        sa.Column("location_id", sa.Integer(), sa.ForeignKey("location.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rules", postgresql.JSONB(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_table("sort_plan_bin")
    op.drop_index("ix_sort_plan_user_id", table_name="sort_plan")
    op.drop_table("sort_plan")
    op.drop_column("printing", "finishes")
    op.drop_column("printing", "rarity")
