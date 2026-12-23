from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from db.model import Base


class SortPlan(Base):
    """A user's named plan of what goes into which of the sorter's bins."""

    __tablename__ = "sort_plan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SortPlanBin(Base):
    """
    One bin of a plan: its label, the location a card sorted into it is booked to (none keeps the
    scan's), and its rules as stored JSON (see `services.sorting.Rule`).
    """

    __tablename__ = "sort_plan_bin"

    plan_id: Mapped[int] = mapped_column(ForeignKey("sort_plan.id", ondelete="CASCADE"), primary_key=True)
    bin: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(80), default="")
    location_id: Mapped[int | None] = mapped_column(ForeignKey("location.id", ondelete="SET NULL"))
    rules: Mapped[list] = mapped_column(JSONB, default=list)
