import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select

from db.cards import Printing, PrintingEmbedding
from db.engine import SessionFactory
from recognition.detection import CARD_HEIGHT, CARD_WIDTH
from recognition.embedding import normalise


class FakeEmbedder:
    """A deterministic Embedder for tests: the image shrunk to 16 × 16 grey values, padded to 512 numbers."""

    def __init__(self, name: str = "fake-model"):
        self.name = name
        self.calls = 0

    def load(self) -> "FakeEmbedder":
        return self

    def embed(self, images: list[np.ndarray]) -> list[list[float]]:
        self.calls += len(images)
        vectors = []
        for image in images:
            grey = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (16, 16), interpolation=cv2.INTER_AREA)
            values = grey.astype(np.float32).ravel() - 128
            vectors.append(normalise(np.concatenate([values, np.zeros(512 - values.size, np.float32)])))
        return vectors


IMAGE_SEEDS = {"c21": 1, "lea": 2, "m19": 3, "isd": 4, "t": 5}
IMAGES = {"c21": "https://img/c21.jpg", "lea": "https://img/lea.jpg", "m19": "https://img/m19-elves.jpg",
          "isd": "https://img/isd-delver.jpg", "t": "https://img/elf-warrior-token.jpg"}


def index_fixture_printings(embedder: "FakeEmbedder") -> None:
    """Stores an embedding of the generated image of every fixture printing, as the image job would."""
    with SessionFactory.begin() as session:
        for printing in session.scalars(select(Printing)):
            vector = embedder.embed([card_image(IMAGE_SEEDS[printing.set_code])])[0]
            session.add(PrintingEmbedding(scryfall_id=printing.scryfall_id, model=embedder.name,
                                          image_url=printing.image_normal, embedding=vector))


def card_image(seed: int) -> np.ndarray:
    """A card-sized image with a pattern of its own per seed, framed like a card with a dark border."""
    rng = np.random.default_rng(seed)
    blocks = rng.integers(0, 256, (6, 4, 3), dtype=np.uint8)
    image = cv2.resize(blocks, (CARD_WIDTH, CARD_HEIGHT), interpolation=cv2.INTER_NEAREST)
    cv2.rectangle(image, (0, 0), (CARD_WIDTH - 1, CARD_HEIGHT - 1), (20, 20, 20), 18)
    return image


def photographed(card: np.ndarray, sideways: bool = False, angle: float | None = None) -> np.ndarray:
    """
    The card on a plain table in a 1280 × 720 frame, slightly tilted, as a camera would see it;
    `sideways` lays it on its left side, `angle` turns it about its centre by that many degrees.
    """
    frame = np.full((720, 1280, 3), 200, np.uint8)
    height, width = card.shape[:2]
    corners = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    if angle is not None:
        scale = 0.6
        half = np.float32([[-width, -height], [width, -height], [width, height], [-width, height]]) * scale / 2
        turn = np.deg2rad(angle)
        rotation = np.float32([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]])
        target = (half @ rotation.T + np.float32([640, 360])).astype(np.float32)
    elif sideways:
        target = np.float32([[300, 560], [300, 160], [860, 170], [850, 570]])
    else:
        target = np.float32([[480, 90], [820, 100], [830, 620], [470, 610]])
    matrix = cv2.getPerspectiveTransform(corners, target)
    warped = cv2.warpPerspective(card, matrix, (1280, 720))
    mask = cv2.warpPerspective(np.full((height, width), 255, np.uint8), matrix, (1280, 720))
    return np.where(mask[..., None] > 0, warped, frame)


UMLAUT_BASES = str.maketrans("äöü", "aou")


def named_card(name: str, seed: int = 1) -> np.ndarray:
    """
    A card image like `card_image` with a light name bar at the top holding the name, as real cards
    have. The bundled font has no umlauts, so ä, ö and ü are drawn as their base letter with two dots above.
    """
    image = card_image(seed)
    cv2.rectangle(image, (18, 26), (CARD_WIDTH - 18, 76), (215, 225, 230), -1)
    canvas = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    draw, font = ImageDraw.Draw(canvas), ImageFont.load_default(size=32)
    plain = name.translate(UMLAUT_BASES)
    draw.text((30, 32), plain, fill=(25, 25, 25), font=font)
    for index, character in enumerate(name):
        if character in "äöü":
            left, width = 30 + font.getlength(plain[:index]), font.getlength(plain[index])
            for x in (left + width * 0.3, left + width * 0.7):
                draw.ellipse((x - 2, 39, x + 2, 43), fill=(25, 25, 25))
    return cv2.cvtColor(np.asarray(canvas), cv2.COLOR_RGB2BGR)
