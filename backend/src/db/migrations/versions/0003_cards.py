"""Cards, printings, tags and sync runs

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        "card",
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("layout", sa.String(32), nullable=False),
        sa.Column("mana_cost", sa.Text(), nullable=False),
        sa.Column("mana_value", sa.Float(), nullable=False),
        sa.Column("type_line", sa.Text(), nullable=False),
        sa.Column("oracle_text", sa.Text(), nullable=False),
        sa.Column("colors", postgresql.ARRAY(sa.String(1)), nullable=False),
        sa.Column("color_identity", postgresql.ARRAY(sa.String(1)), nullable=False),
        sa.Column("keywords", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("produced_mana", postgresql.ARRAY(sa.String(1)), nullable=False),
        sa.Column("legalities", postgresql.JSONB(), nullable=False),
        sa.Column("edhrec_rank", sa.Integer()),
        sa.Column("image_normal", sa.Text()),
        sa.Column("image_art_crop", sa.Text()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_card_name_trgm", "card", ["name"], postgresql_using="gin",
                    postgresql_ops={"name": "gin_trgm_ops"})
    op.create_table(
        "printing",
        sa.Column("scryfall_id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), sa.ForeignKey("card.oracle_id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("set_code", sa.String(16), nullable=False),
        sa.Column("set_name", sa.Text(), nullable=False),
        sa.Column("collector_number", sa.String(32), nullable=False),
        sa.Column("lang", sa.String(8), nullable=False),
        sa.Column("released_at", sa.Date()),
        sa.Column("image_normal", sa.Text()),
        sa.Column("image_art_crop", sa.Text()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_printing_oracle_id", "printing", ["oracle_id"])
    op.create_table(
        "card_tag",
        sa.Column("oracle_id", sa.Uuid(as_uuid=False), sa.ForeignKey("card.oracle_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("tag", sa.String(48), primary_key=True),
    )
    op.create_index("ix_card_tag_tag", "card_tag", ["tag"])
    op.create_table(
        "sync_run",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("detail", sa.Text(), nullable=False),
    )
    op.create_index("ix_sync_run_kind_started_at", "sync_run", ["kind", "started_at"])


def downgrade() -> None:
    op.drop_table("sync_run")
    op.drop_table("card_tag")
    op.drop_table("printing")
    op.drop_table("card")
