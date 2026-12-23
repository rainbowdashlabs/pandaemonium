from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from pgvector.sqlalchemy import Vector
from sqlalchemy.orm import Mapped, mapped_column

from db.model import Base

EMBEDDING_DIMENSIONS = 512
TEXT_EMBEDDING_DIMENSIONS = 384


class Card(Base):
    """
    One Magic card as the rules know it (Scryfall's oracle card), whatever its printings. Faces of
    double-faced and split cards are joined: texts with a line `//` between them, colours merged.
    """

    __tablename__ = "card"

    oracle_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    layout: Mapped[str] = mapped_column(String(32))
    mana_cost: Mapped[str] = mapped_column(Text, default="")
    mana_value: Mapped[float] = mapped_column(Float, default=0)
    type_line: Mapped[str] = mapped_column(Text, default="")
    oracle_text: Mapped[str] = mapped_column(Text, default="")
    colors: Mapped[list[str]] = mapped_column(ARRAY(String(1)), default=list)
    color_identity: Mapped[list[str]] = mapped_column(ARRAY(String(1)), default=list)
    keywords: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    produced_mana: Mapped[list[str]] = mapped_column(ARRAY(String(1)), default=list)
    legalities: Mapped[dict] = mapped_column(JSONB, default=dict)
    edhrec_rank: Mapped[int | None] = mapped_column(Integer)
    image_normal: Mapped[str | None] = mapped_column(Text)
    image_art_crop: Mapped[str | None] = mapped_column(Text)
    price_eur: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_card_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
    )


class Printing(Base):
    """
    One printing of a card in a set, with its images; `printed_name` is the name printed on a
    non-English printing, `rarity` Scryfall's rarity (common, uncommon, rare, mythic, special, bonus)
    and `finishes` the finishes it was printed in (nonfoil, foil, etched).
    """

    __tablename__ = "printing"

    scryfall_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    oracle_id: Mapped[str] = mapped_column(ForeignKey("card.oracle_id", ondelete="CASCADE"))
    set_code: Mapped[str] = mapped_column(String(16))
    set_name: Mapped[str] = mapped_column(Text)
    collector_number: Mapped[str] = mapped_column(String(32))
    lang: Mapped[str] = mapped_column(String(8))
    printed_name: Mapped[str | None] = mapped_column(Text)
    released_at: Mapped[date | None] = mapped_column(Date)
    image_normal: Mapped[str | None] = mapped_column(Text)
    image_art_crop: Mapped[str | None] = mapped_column(Text)
    price_eur: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    price_eur_foil: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    price_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    price_usd_foil: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    rarity: Mapped[str | None] = mapped_column(String(16))
    finishes: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_printing_oracle_id", "oracle_id"),
        Index("ix_printing_set_code_collector_number", "set_code", "collector_number"),
        Index("ix_printing_printed_name_trgm", "printed_name", postgresql_using="gin",
              postgresql_ops={"printed_name": "gin_trgm_ops"}),
    )


class PrintingEmbedding(Base):
    """
    The embedding of a printing's image that card recognition searches, with the model that made
    it and the image address it was made from. A row whose model or address no longer matches is
    made anew. Kept apart from `printing`, so the daily card import never rewrites the vector index.
    """

    __tablename__ = "printing_embedding"

    scryfall_id: Mapped[str] = mapped_column(ForeignKey("printing.scryfall_id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(80))
    image_url: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))

    __table_args__ = (
        Index("ix_printing_embedding_embedding", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )


class PrintingArtEmbedding(Base):
    """
    The embedding of a basic land printing's artwork (Scryfall's art crop), with the model and the
    image address it was made from; it tells apart the many printings of a basic land, which the
    whole card's image barely does.
    """

    __tablename__ = "printing_art_embedding"

    scryfall_id: Mapped[str] = mapped_column(ForeignKey("printing.scryfall_id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(80))
    image_url: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))


class CardTextEmbedding(Base):
    """
    The embedding of a card's rules text and type line the builder compares cards by, with the
    model that made it and a hash of the text, so a changed text or model is embedded anew.
    """

    __tablename__ = "card_text_embedding"

    oracle_id: Mapped[str] = mapped_column(ForeignKey("card.oracle_id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(80))
    text_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(Vector(TEXT_EMBEDDING_DIMENSIONS))


class CardTag(Base):
    """A role or mechanic of a card, from the tag catalogue."""

    __tablename__ = "card_tag"

    oracle_id: Mapped[str] = mapped_column(ForeignKey("card.oracle_id", ondelete="CASCADE"), primary_key=True)
    tag: Mapped[str] = mapped_column(String(48), primary_key=True)

    __table_args__ = (Index("ix_card_tag_tag", "tag"),)


class SyncRun(Base):
    """One run of a card data job: when, how it ended and what it did."""

    __tablename__ = "sync_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (Index("ix_sync_run_kind_started_at", "kind", "started_at"),)
