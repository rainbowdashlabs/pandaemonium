"""Prices of printings and the cheapest price of each card

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

PRINTING_PRICES = ("price_eur", "price_eur_foil", "price_usd", "price_usd_foil")


def upgrade() -> None:
    for column in PRINTING_PRICES:
        op.add_column("printing", sa.Column(column, sa.Numeric(10, 2), nullable=True))
    op.add_column("card", sa.Column("price_eur", sa.Numeric(10, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("card", "price_eur")
    for column in PRINTING_PRICES:
        op.drop_column("printing", column)
