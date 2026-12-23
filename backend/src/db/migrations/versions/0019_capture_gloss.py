"""The gloss image of a scan capture and how its finish was decided, for checking the foil detection later

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("scan_capture", sa.Column("gloss_path", sa.Text(), nullable=True))
    op.add_column("scan_capture", sa.Column("foil_source", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("scan_capture", "foil_source")
    op.drop_column("scan_capture", "gloss_path")
