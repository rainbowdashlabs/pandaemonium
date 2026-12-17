"""Scan captures keep the camera picture around the card

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("scan_capture", sa.Column("surround_path", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("scan_capture", "surround_path")
