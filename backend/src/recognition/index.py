import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np
from sqlalchemy import and_, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from db.cards import Card, Printing, PrintingArtEmbedding, PrintingEmbedding
from recognition.detection import decode_image
from recognition.embedding import Embedder
from services.scryfall import HEADERS

logger = logging.getLogger(__name__)

BATCH = 64
DOWNLOADS = 8


def small_image_url(normal_url: str) -> str:
    """Scryfall's small image (146 × 204) of a printing, enough for a model that sees 224 pixels; same path as `normal`."""
    return normal_url.replace("/normal/", "/small/", 1)


def _current(model: str):
    """The condition that a printing's embedding exists, stems from `model` and from its current image."""
    return exists().where(PrintingEmbedding.scryfall_id == Printing.scryfall_id, PrintingEmbedding.model == model,
                          PrintingEmbedding.image_url == Printing.image_normal)


def _stale(model: str):
    """Printings with an image whose embedding is missing, from another model or from an older image."""
    return and_(Printing.image_normal.is_not(None), ~_current(model))


def missing_embeddings(session: Session, model: str) -> int:
    """How many printings still need an embedding from `model`."""
    return session.scalar(select(func.count()).select_from(Printing).where(_stale(model)))


def indexed_printings(session: Session, model: str) -> int:
    """How many printings have a current embedding from `model`."""
    return session.scalar(select(func.count()).select_from(Printing).where(
        Printing.image_normal.is_not(None), _current(model)))


def build_index(session_factory: sessionmaker[Session], client: httpx.Client, embedder: Embedder,
                fetch: Callable[[httpx.Client, str], np.ndarray | None] | None = None) -> dict[str, int]:
    """
    Embeds the image of every printing whose embedding is missing, stems from another model or from
    an older image (Scryfall replaces preview images, and the address changes with them), a batch
    at a time in the order of their ids, each batch in its own transaction, so an interrupted run
    keeps its progress and the next run continues; images that fail to load are tried again by the
    next run. Images are downloaded in parallel and never stored. Returns how many printings were
    embedded and how many images could not be loaded.
    """
    fetch = fetch or _download
    embedder.load()
    embedded = failed = 0
    after = None
    with ThreadPoolExecutor(DOWNLOADS) as pool:
        while True:
            with session_factory() as session:
                batch = session.execute(
                    select(Printing.scryfall_id, Printing.image_normal)
                    .where(_stale(embedder.name), Printing.scryfall_id > after if after else True)
                    .order_by(Printing.scryfall_id).limit(BATCH)).all()
            if not batch:
                break
            after = batch[-1][0]
            images = list(pool.map(lambda row: fetch(client, small_image_url(row[1])), batch))
            loaded = [(row, image) for row, image in zip(batch, images) if image is not None]
            failed += len(batch) - len(loaded)
            if loaded:
                vectors = embedder.embed([image for _, image in loaded])
                rows = [{"scryfall_id": scryfall_id, "model": embedder.name, "image_url": image_url, "embedding": vector}
                        for ((scryfall_id, image_url), _), vector in zip(loaded, vectors)]
                statement = insert(PrintingEmbedding).values(rows)
                with session_factory.begin() as session:
                    session.execute(statement.on_conflict_do_update(
                        index_elements=["scryfall_id"],
                        set_={"model": statement.excluded.model, "image_url": statement.excluded.image_url,
                              "embedding": statement.excluded.embedding}))
                embedded += len(loaded)
            if embedded and embedded % (BATCH * 50) < BATCH:
                logger.info("Embedded %s printing images", embedded)
    return {"embedded": embedded, "failed": failed}


def _download(client: httpx.Client, url: str) -> np.ndarray | None:
    """An image from Scryfall's image host, None after a failure."""
    try:
        response = client.get(url, headers={"User-Agent": HEADERS["User-Agent"]})
        if response.status_code != 200:
            return None
        return decode_image(response.content)
    except httpx.HTTPError:
        return None


def _art_stale(model: str):
    """English basic land printings with an art crop whose artwork embedding is missing, from another model or an older image."""
    current = exists().where(PrintingArtEmbedding.scryfall_id == Printing.scryfall_id, PrintingArtEmbedding.model == model,
                             PrintingArtEmbedding.image_url == Printing.image_art_crop)
    basic = exists().where(Card.oracle_id == Printing.oracle_id, Card.type_line.like("Basic%Land%"))
    return and_(Printing.image_art_crop.is_not(None), Printing.lang == "en", basic, ~current)


def build_art_index(session_factory: sessionmaker[Session], client: httpx.Client, embedder: Embedder,
                    fetch: Callable[[httpx.Client, str], np.ndarray | None] | None = None) -> dict[str, int]:
    """
    Embeds the artwork (Scryfall's art crop) of every English basic land printing whose artwork
    embedding is missing or stale, as `build_index` does for whole cards; printings in other
    languages share the artwork of their English twin. Returns how many were embedded and how many
    images could not be loaded.
    """
    fetch = fetch or _download
    embedder.load()
    embedded = failed = 0
    after = None
    with ThreadPoolExecutor(DOWNLOADS) as pool:
        while True:
            with session_factory() as session:
                batch = session.execute(
                    select(Printing.scryfall_id, Printing.image_art_crop)
                    .where(_art_stale(embedder.name), Printing.scryfall_id > after if after else True)
                    .order_by(Printing.scryfall_id).limit(BATCH)).all()
            if not batch:
                break
            after = batch[-1][0]
            images = list(pool.map(lambda row: fetch(client, row[1]), batch))
            loaded = [(row, image) for row, image in zip(batch, images) if image is not None]
            failed += len(batch) - len(loaded)
            if loaded:
                vectors = embedder.embed([image for _, image in loaded])
                rows = [{"scryfall_id": scryfall_id, "model": embedder.name, "image_url": image_url, "embedding": vector}
                        for ((scryfall_id, image_url), _), vector in zip(loaded, vectors)]
                statement = insert(PrintingArtEmbedding).values(rows)
                with session_factory.begin() as session:
                    session.execute(statement.on_conflict_do_update(
                        index_elements=["scryfall_id"],
                        set_={"model": statement.excluded.model, "image_url": statement.excluded.image_url,
                              "embedding": statement.excluded.embedding}))
                embedded += len(loaded)
    return {"art_embedded": embedded, "art_failed": failed}
