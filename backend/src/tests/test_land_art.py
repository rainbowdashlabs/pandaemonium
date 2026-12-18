import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cv2
import httpx
import numpy as np
from sqlalchemy import select

from db.cards import Card, Printing, PrintingArtEmbedding
from db.engine import SessionFactory
from recognition.art import art_region, land_printings
from recognition.detection import CARD_HEIGHT, CARD_WIDTH
from recognition.index import build_art_index
from recognition.results import Candidate
from services.card_data import sync_cards
from tests.database import DatabaseTestCase
from tests.recognition_fixtures import FakeEmbedder
from tests.scryfall_fixtures import FakeScryfall

FOREST = str(uuid.uuid4())
PRINTINGS = {name: str(uuid.uuid4()) for name in ("first", "second", "second_de")}


def artwork(seed: int) -> np.ndarray:
    """An artwork with a pattern of its own per seed."""
    rng = np.random.default_rng(seed)
    return cv2.resize(rng.integers(0, 256, (5, 7, 3), dtype=np.uint8), (420, 306), interpolation=cv2.INTER_NEAREST)


def forest_card(seed: int) -> np.ndarray:
    """A straightened basic land: plain frame, the artwork in its picture box."""
    card = np.full((CARD_HEIGHT, CARD_WIDTH, 3), 200, np.uint8)
    top, left = int(CARD_HEIGHT * 0.11), int(CARD_WIDTH * 0.08)
    box = art_region(card)
    card[top:top + box.shape[0], left:left + box.shape[1]] = cv2.resize(artwork(seed), (box.shape[1], box.shape[0]))
    return card


class LandArtTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        now = datetime.now(UTC)
        with SessionFactory.begin() as session:
            session.add(Card(oracle_id=FOREST, name="Forest", layout="normal", mana_cost="", mana_value=0,
                             type_line="Basic Land — Forest", oracle_text="({T}: Add {G}.)", colors=[], color_identity=["G"],
                             keywords=[], produced_mana=["G"], legalities={"commander": "legal"}, edhrec_rank=None,
                             updated_at=now))
            session.flush()
            for key, number, lang in (("first", "1", "en"), ("second", "2", "en"), ("second_de", "2", "de")):
                session.add(Printing(scryfall_id=PRINTINGS[key], oracle_id=FOREST, set_code="lnd", set_name="Lands",
                                     collector_number=number, lang=lang, printed_name="Wald" if lang == "de" else None,
                                     image_normal=f"https://img/{key}.jpg", image_art_crop=f"https://img/{key}-art.jpg",
                                     updated_at=now))
        self.embedder = FakeEmbedder()
        seeds = {"https://img/first-art.jpg": 11, "https://img/second-art.jpg": 12}
        self.result = build_art_index(SessionFactory, httpx.Client(), self.embedder,
                                      fetch=lambda _client, url: artwork(seeds[url]) if url in seeds else None)

    def candidate(self, lang: str = "en") -> Candidate:
        return Candidate(oracle_id=FOREST, name="Forest", similarity=0.9, printing_id=PRINTINGS["first"], set_code="lnd",
                         collector_number="1", image_normal=None, type_line="Basic Land — Forest", lang=lang)

    def test_only_english_basic_land_artworks_are_indexed(self):
        self.assertEqual({"art_embedded": 2, "art_failed": 0}, self.result)
        self.assertEqual({PRINTINGS["first"], PRINTINGS["second"]}, set(self.session.scalars(select(PrintingArtEmbedding.scryfall_id))))

    def test_the_artwork_decides_the_printing_in_the_candidates_language(self):
        chosen, german = land_printings(self.session, self.embedder,
                                        [(self.candidate(), forest_card(12)), (self.candidate("de"), forest_card(12))])
        self.assertEqual((PRINTINGS["second"], "2"), (chosen.printing_id, chosen.collector_number))
        self.assertEqual((PRINTINGS["second_de"], "Wald"), (german.printing_id, german.printed_name))
        self.assertEqual(4, self.embedder.calls - 2)

    def test_a_full_art_land_is_matched_by_the_whole_card(self):
        full = cv2.resize(artwork(13), (CARD_WIDTH, CARD_HEIGHT))
        with SessionFactory.begin() as session:
            session.get(PrintingArtEmbedding, PRINTINGS["first"]).embedding = self.embedder.embed([artwork(13)])[0]
        chosen, = land_printings(self.session, self.embedder, [(self.candidate(), full)])
        self.assertEqual(PRINTINGS["first"], chosen.printing_id)

    def test_other_cards_are_left_alone(self):
        ring = Candidate(oracle_id=FOREST, name="Sol Ring", similarity=0.9, printing_id="p", set_code="c21",
                         collector_number="263", image_normal=None, type_line="Artifact")
        self.assertEqual([ring], land_printings(self.session, self.embedder, [(ring, forest_card(12))]))
