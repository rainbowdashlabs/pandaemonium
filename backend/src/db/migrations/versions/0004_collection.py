"""Locations, collection entries and the printing lookup by set and number

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_printing_set_code_collector_number", "printing", ["set_code", "collector_number"])
    op.create_table(
        "location",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "name", name="uq_location_user_id_name"),
    )
    op.create_table(
        "collection_entry",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), sa.ForeignKey("card.oracle_id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("location_id", sa.Integer(), sa.ForeignKey("location.id", ondelete="SET NULL")),
        sa.Column("printing_id", sa.Uuid(as_uuid=False), sa.ForeignKey("printing.scryfall_id", ondelete="SET NULL")),
        sa.Column("foil", sa.Boolean(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
    )
    op.create_index("ix_collection_entry_user_id_oracle_id", "collection_entry", ["user_id", "oracle_id"])
    op.create_index("uq_collection_entry_slot", "collection_entry",
                    ["user_id", "oracle_id", "location_id", "printing_id", "foil"], unique=True,
                    postgresql_nulls_not_distinct=True)


def downgrade() -> None:
    op.drop_table("collection_entry")
    op.drop_table("location")
    op.drop_index("ix_printing_set_code_collector_number", "printing")
