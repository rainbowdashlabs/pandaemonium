from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from db.model import Base


class Deck(Base):
    """
    A user's deck in a format. Commanders are cards on the `commander` board. `mechanics` are the
    tags the deck is built around, the starting point of the builder. `location_id` is the
    location where the deck's cards lie once cards were scanned into it.
    """

    __tablename__ = "deck"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    format: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(Text, default="")
    mechanics: Mapped[list[str]] = mapped_column(ARRAY(String(48)), default=list)
    location_id: Mapped[int | None] = mapped_column(ForeignKey("location.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_deck_user_id", "user_id"),)


class DeckCard(Base):
    """Copies of a card on one board of a deck: commander, main deck, sideboard or maybe."""

    __tablename__ = "deck_card"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("deck.id", ondelete="CASCADE"))
    oracle_id: Mapped[str] = mapped_column(ForeignKey("card.oracle_id", ondelete="RESTRICT"))
    board: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("deck_id", "oracle_id", "board", name="uq_deck_card_deck_id"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("board IN ('commander', 'main', 'side', 'maybe')", name="board"),
        Index("ix_deck_card_oracle_id", "oracle_id"),
    )
