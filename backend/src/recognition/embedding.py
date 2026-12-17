import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np
from PIL import Image


class Embedder(Protocol):
    """Turns card images into vectors whose cosine similarity measures how alike the images look."""

    name: str

    def load(self) -> object:
        """Makes the model ready, so the first image does not wait for it."""

    def embed(self, images: list[np.ndarray]) -> list[list[float]]:
        """One normalised vector per BGR image."""


class FastEmbedder:
    """
    An Embedder on a fastembed image model (ONNX Runtime, CPU). `load` downloads the model into
    `cache_dir` and loads it once, checking that it makes vectors of `dimensions` numbers, the size
    of the index column; the server calls it at start, so no scan waits for the download. Only
    loading takes the lock: an ONNX Runtime session runs from several threads at once, so a scan
    never waits for a batch of the image job.
    """

    def __init__(self, name: str, cache_dir: Path, dimensions: int):
        self.name = name
        self._cache_dir = cache_dir
        self._dimensions = dimensions
        self._model = None
        self._lock = threading.Lock()

    def load(self):
        """The loaded model; downloads and checks it on the first call."""
        with self._lock:
            if self._model is None:
                from fastembed import ImageEmbedding
                model = ImageEmbedding(self.name, cache_dir=str(self._cache_dir))
                size = len(next(iter(model.embed([Image.new("RGB", (8, 8))]))))
                if size != self._dimensions:
                    raise ValueError(f"{self.name} makes vectors of {size} numbers, the index holds {self._dimensions}")
                self._model = model
            return self._model

    def embed(self, images: list[np.ndarray]) -> list[list[float]]:
        pictures = [Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)) for image in images]
        return [normalise(vector) for vector in self.load().embed(pictures, batch_size=16)]


def normalise(vector: Iterable[float]) -> list[float]:
    """The vector scaled to length one, so cosine similarity is a dot product."""
    array = np.asarray(list(vector), dtype=np.float32)
    length = float(np.linalg.norm(array))
    return (array / length if length else array).tolist()
