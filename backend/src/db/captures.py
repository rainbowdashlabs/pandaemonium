from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from db.model import Base


class ScanCapture(Base):
    """
    One decision of a scan with the straightened card image it was made on: the card and printing
    booked (or picked or turned down in the review list), how sure the recognition was (best
    similarity, margin to the second card, the name OCR read and how surely, how closely it matched),
    the three best candidates, where on a sheet the card lay and which model saw it. `path` is the
    image file, relative to the data folder; `surround_path`, where there is one, the camera picture
    around the card before it was cut out, so cutting out can be measured again. The links to the collection entry and the deck are
    cleared when those go; the capture stays. `outcome` is counted, picked, dismissed or open (a
    review not answered yet). A rescan stores what the current recognition sees in the `rescan_`
    fields and whether that differs. A card the sorter looked at under its gloss light keeps that
    image too (`gloss_path`), and `foil_source` holds which signal decided its finish (`finishes`,
    `collector`, `gloss`, or `unsure`).
    """

    __tablename__ = "scan_capture"

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    path: Mapped[str] = mapped_column(Text)
    surround_path: Mapped[str | None] = mapped_column(Text)
    gloss_path: Mapped[str | None] = mapped_column(Text)
    foil_source: Mapped[str | None] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(16))
    oracle_id: Mapped[str | None] = mapped_column(ForeignKey("card.oracle_id", ondelete="SET NULL"))
    printing_id: Mapped[str | None] = mapped_column(ForeignKey("printing.scryfall_id", ondelete="SET NULL"))
    foil: Mapped[bool] = mapped_column(Boolean, default=False)
    similarity: Mapped[float | None] = mapped_column(Float)
    margin: Mapped[float | None] = mapped_column(Float)
    read_name: Mapped[str | None] = mapped_column(Text)
    read_confidence: Mapped[float | None] = mapped_column(Float)
    name_similarity: Mapped[float | None] = mapped_column(Float)
    candidates: Mapped[list] = mapped_column(JSONB, default=list)
    template: Mapped[str | None] = mapped_column(String(16))
    slot: Mapped[int | None] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(80))
    entry_id: Mapped[int | None] = mapped_column(ForeignKey("collection_entry.id", ondelete="SET NULL"))
    deck_id: Mapped[int | None] = mapped_column(ForeignKey("deck.id", ondelete="SET NULL"))
    rescan_oracle_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False))
    rescan_printing_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False))
    rescan_margin: Mapped[float | None] = mapped_column(Float)
    rescan_state: Mapped[str | None] = mapped_column(String(16))
    rescanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_scan_capture_user_id_captured_at", "user_id", "captured_at"),
                      Index("ix_scan_capture_entry_id", "entry_id"))
