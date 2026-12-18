from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from db.model import Base


class StoredPairing(Base):
    """
    A phone pairing kept across restarts of the server: its token (the phone's permission), the
    user, when it was made and until when a first phone may come, whether a phone has come and
    since when it is gone, where and how the phone books cards, and the hash of the watching
    page's session, which the phone's frames are checked against.
    """

    __tablename__ = "scan_pairing"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    phone_seen: Mapped[bool] = mapped_column(Boolean, default=False)
    phone_left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    location_id: Mapped[int | None] = mapped_column(ForeignKey("location.id", ondelete="SET NULL"))
    deck_id: Mapped[int | None] = mapped_column(ForeignKey("deck.id", ondelete="SET NULL"))
    check_id: Mapped[int | None] = mapped_column(ForeignKey("deck_check.id", ondelete="SET NULL"))
    keep_printing: Mapped[bool] = mapped_column(Boolean, default=False)
    from_stock: Mapped[bool] = mapped_column(Boolean, default=True)
    foil: Mapped[bool] = mapped_column(Boolean, default=False)
    session_hash: Mapped[str | None] = mapped_column(Text)
