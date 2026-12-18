from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from db.model import Base


class DeckCheck(Base):
    """
    A check of a physical deck against its list: started, finished (None while it runs, so it can
    be paused and taken up again), whether the sideboard counts, and on finishing how many copies
    were missing and how many too many, for the deck's history.
    """

    __tablename__ = "deck_check"
    __table_args__ = (Index("uq_deck_check_running", "deck_id", unique=True, postgresql_where=text("finished_at IS NULL")),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    deck_id: Mapped[int] = mapped_column(ForeignKey("deck.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    include_side: Mapped[bool] = mapped_column(Boolean, default=False)
    missing: Mapped[int | None] = mapped_column(Integer)
    extra: Mapped[int | None] = mapped_column(Integer)


class DeckCheckLine(Base):
    """
    One card a check has met: how many copies were scanned (the printing of the last one), and
    whether a difference to the list is accepted as it is.
    """

    __tablename__ = "deck_check_line"

    check_id: Mapped[int] = mapped_column(ForeignKey("deck_check.id", ondelete="CASCADE"), primary_key=True)
    oracle_id: Mapped[str] = mapped_column(ForeignKey("card.oracle_id", ondelete="CASCADE"), primary_key=True)
    scanned: Mapped[int] = mapped_column(Integer, default=0)
    printing_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False), ForeignKey("printing.scryfall_id",
                                                                                        ondelete="SET NULL"))
    accepted: Mapped[bool] = mapped_column(Boolean, default=False)
