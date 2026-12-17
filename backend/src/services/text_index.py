import hashlib
import threading
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from db.cards import Card, CardTextEmbedding
from recognition.embedding import normalise
from services.card_import import TOKEN_LAYOUTS

BATCH = 256


class TextEmbedder(Protocol):
    """Turns card texts into vectors whose cosine similarity measures how alike the cards play."""

    name: str

    def embed(self, texts: list[str]) -> list[list[float]]:
        """One normalised vector per text."""


class FastTextEmbedder:
    """A TextEmbedder on a fastembed text model, downloaded into `cache_dir` and loaded on first use."""

    def __init__(self, name: str, cache_dir: Path, dimensions: int):
        self.name = name
        self._cache_dir = cache_dir
        self._dimensions = dimensions
        self._model = None
        self._lock = threading.Lock()

    def _loaded(self):
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding
                model = TextEmbedding(self.name, cache_dir=str(self._cache_dir))
                size = len(next(iter(model.embed(["probe"]))))
                if size != self._dimensions:
                    raise ValueError(f"{self.name} makes vectors of {size} numbers, the index holds {self._dimensions}")
                self._model = model
            return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [normalise(vector) for vector in self._loaded().embed(texts, batch_size=64)]


def card_text(card: Card) -> str:
    """What the builder compares: type line and rules text, with the card's own name replaced, so names do not make cards alike."""
    text = card.oracle_text
    for name in {card.name, *card.name.split(" // ")}:
        text = text.replace(name, "this card")
    return f"{card.type_line}\n{text}"


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def build_text_index(session_factory: sessionmaker[Session], embedder: TextEmbedder) -> dict[str, int]:
    """
    Walks all cards but tokens (the builder has no use for them) in the order of their ids, a page
    at a time, and embeds those whose embedding is missing or stems from another model or text,
    each page in its own transaction. Returns how many cards were embedded.
    """
    embedded = 0
    after = None
    while True:
        with session_factory() as session:
            page = session.execute(
                select(Card, CardTextEmbedding.model, CardTextEmbedding.text_hash)
                .outerjoin(CardTextEmbedding, CardTextEmbedding.oracle_id == Card.oracle_id)
                .where(Card.oracle_id > after if after else True, Card.layout.not_in(TOKEN_LAYOUTS))
                .order_by(Card.oracle_id).limit(BATCH)).all()
        if not page:
            break
        after = page[-1][0].oracle_id
        texts = {card.oracle_id: card_text(card) for card, _, _ in page}
        due = [card for card, model, stored in page
               if model != embedder.name or stored != text_hash(texts[card.oracle_id])]
        if not due:
            continue
        vectors = embedder.embed([texts[card.oracle_id] for card in due])
        rows = [{"oracle_id": card.oracle_id, "model": embedder.name, "text_hash": text_hash(texts[card.oracle_id]),
                 "embedding": vector} for card, vector in zip(due, vectors)]
        statement = insert(CardTextEmbedding).values(rows)
        with session_factory.begin() as session:
            session.execute(statement.on_conflict_do_update(
                index_elements=["oracle_id"],
                set_={"model": statement.excluded.model, "text_hash": statement.excluded.text_hash,
                      "embedding": statement.excluded.embedding}))
        embedded += len(due)
    return {"embedded": embedded}
