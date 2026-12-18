from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from db.model import Base


class Location(Base):
    """A place where a user keeps cards, such as a box or a binder. Names are unique per user."""

    __tablename__ = "location"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_location_user_id_name"),)


class CollectionEntry(Base):
    """
    Copies of one card a user owns, at one location (or none), of one printing (or unknown) and
    foil or not. Adding more of the same combination raises the quantity instead of adding a row.
    Cards and printings in a collection are never deleted by a card import. Deleting a user would
    first have to delete their entries: the cascade over `location` clears location ids, which can
    collide in the slot index before the entries themselves go.
    """

    __tablename__ = "collection_entry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    oracle_id: Mapped[str] = mapped_column(ForeignKey("card.oracle_id", ondelete="RESTRICT"))
    location_id: Mapped[int | None] = mapped_column(ForeignKey("location.id", ondelete="SET NULL"))
    printing_id: Mapped[str | None] = mapped_column(ForeignKey("printing.scryfall_id", ondelete="SET NULL"))
    foil: Mapped[bool] = mapped_column(Boolean, default=False)
    quantity: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("ix_collection_entry_user_id_oracle_id", "user_id", "oracle_id"),
        Index("uq_collection_entry_slot", "user_id", "oracle_id", "location_id", "printing_id", "foil",
              unique=True, postgresql_nulls_not_distinct=True),
    )
