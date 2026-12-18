import tempfile
import uuid
from unittest import mock
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from db.cards import Card
from db.engine import SessionFactory
from recognition.ocr import NameCheck, NameMatch, ReadName, match_name, name_similarity
from recognition.search import Candidate, Recognition
from services.card_data import sync_cards
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import DELVER, GERMAN_ELVES, LLANOWAR, SOL_RING, FakeScryfall


class NameMatchTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])

    def test_similarity_ignores_case_spaces_and_punctuation(self):
        self.assertEqual(1.0, name_similarity("LlanowarElves", "Llanowar Elves"))
        self.assertGreater(name_similarity("UanowarElvos", "Llanowar Elves"), 0.75)
        self.assertEqual(0.0, name_similarity("", "Sol Ring"))

    def test_read_names_match_english_and_german_names(self):
        match = match_name(self.session, "Elfen yon Llanowar.", [SOL_RING])
        self.assertEqual((LLANOWAR, "de"), (match.oracle_id, match.lang))
        self.assertGreater(match.similarity, 0.9)
        english = match_name(self.session, "Llanowar Elves", [])
        self.assertEqual((LLANOWAR, "en"), (english.oracle_id, english.lang))

    def test_the_front_face_of_a_double_faced_card_counts(self):
        english = match_name(self.session, "Delver of Secrets", [DELVER])
        german = match_name(self.session, "Geheimnissucher", [DELVER])
        self.assertEqual((DELVER, "en", 1.0), (english.oracle_id, english.lang, english.similarity))
        self.assertEqual((DELVER, "de", 1.0), (german.oracle_id, german.lang, german.similarity))

    def test_nothing_read_matches_nothing(self):
        self.assertIsNone(match_name(self.session, " .", [SOL_RING]))


class FakeReader:
    """Reads whatever text it was given, as if OCR had read it from the name line, and the given lines anywhere else."""

    def __init__(self, text: str, lines: tuple[str, ...] = ()):
        self.text = text
        self.lines = list(lines)
        self.reads = 0
        self.line_reads = 0

    def read(self, card) -> ReadName:
        self.reads += 1
        return ReadName(self.text, 0.9)

    def read_lines(self, image) -> list[str]:
        self.line_reads += 1
        return self.lines


def candidate(oracle_id: str, name: str, printing_id: str, set_code: str, number: str, similarity: float,
              lang: str = "en") -> Candidate:
    return Candidate(oracle_id=oracle_id, name=name, similarity=similarity, printing_id=printing_id, set_code=set_code,
                     collector_number=number, image_normal=None, lang=lang)


ELVES_EN = candidate(LLANOWAR, "Llanowar Elves", "66666666-6666-6666-6666-666666666666", "m19", "314", 0.90)
RING = candidate(SOL_RING, "Sol Ring", "11111111-1111-1111-1111-111111111111", "c21", "263", 0.89)
DELVER_EN = candidate(DELVER, "Delver of Secrets // Insectile Aberration", "77777777-7777-7777-7777-777777777777",
                      "isd", "51", 0.5)
IMAGE = np.zeros((680, 488, 3), np.uint8)


class NameCheckTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])

    def refine(self, text: str, recognition: Recognition) -> tuple[Recognition, FakeReader]:
        reader = FakeReader(text)
        return NameCheck(reader, min_margin=0.05, min_similarity=0.75).refine(self.session, recognition, IMAGE), reader

    def test_a_read_german_name_picks_the_german_twin_and_makes_it_certain(self):
        result, _ = self.refine("Elfen von Llanowar", Recognition(None, [ELVES_EN, RING], 0.01))
        best = result.candidates[0]
        self.assertEqual((LLANOWAR, GERMAN_ELVES, "de", "Elfen von Llanowar"),
                         (best.oracle_id, best.printing_id, best.lang, best.printed_name))
        self.assertEqual(0.05, result.margin)

    def test_the_read_name_reorders_uncertain_candidates(self):
        result, _ = self.refine("Sol Ring", Recognition(None, [ELVES_EN, RING], 0.01))
        self.assertEqual([SOL_RING, LLANOWAR], [entry.oracle_id for entry in result.candidates])

    def test_a_card_the_image_missed_counts_when_its_title_is_read_clearly(self):
        result, _ = self.refine("Geheimnissucher", Recognition(None, [ELVES_EN, RING], 0.01))
        self.assertEqual([DELVER, LLANOWAR], [entry.oracle_id for entry in result.candidates])
        self.assertEqual(("de", 0.05), (result.candidates[0].lang, result.margin))

    def test_a_card_the_image_missed_goes_to_review_on_a_weaker_read(self):
        result, _ = self.refine("Geheimsucher", Recognition(None, [ELVES_EN, RING], 0.01))
        self.assertEqual((DELVER, 0.0), (result.candidates[0].oracle_id, result.margin))

    def test_a_certain_card_without_twins_is_not_read(self):
        result, reader = self.refine("Geheimnissucher", Recognition(None, [RING, ELVES_EN], 0.2))
        self.assertEqual((0, SOL_RING), (reader.reads, result.candidates[0].oracle_id))

    def test_a_certain_card_with_a_twin_takes_the_language_read(self):
        result, reader = self.refine("Elfen von Llanowar", Recognition(None, [ELVES_EN, RING], 0.2))
        self.assertEqual(1, reader.reads)
        self.assertEqual((GERMAN_ELVES, 0.2), (result.candidates[0].printing_id, result.margin))
        self.assertEqual(("Elfen von Llanowar", 1.0), (result.read_name, result.name_similarity))

    def test_a_clearly_read_title_overrules_a_certain_image(self):
        result, _ = self.refine("Sol Ring", Recognition(None, [ELVES_EN, RING], 0.2))
        self.assertEqual([SOL_RING, LLANOWAR], [entry.oracle_id for entry in result.candidates])
        self.assertEqual(0.2, result.margin)

    def test_a_cut_off_title_that_is_part_of_the_certain_cards_name_confirms_it(self):
        other = NameMatch(SOL_RING, "en", 1.0)
        with mock.patch("recognition.ocr.match_name", return_value=other):
            result, _ = self.refine("von Llanowar", Recognition(None, [ELVES_EN, RING], 0.2))
            short, _ = self.refine("Elfen", Recognition(None, [ELVES_EN, RING], 0.2))
        self.assertEqual((LLANOWAR, "de"), (result.candidates[0].oracle_id, result.candidates[0].lang))
        self.assertEqual(SOL_RING, short.candidates[0].oracle_id)

    def test_a_weak_read_does_not_overrule_a_certain_image(self):
        result, _ = self.refine("Sol Rinq x", Recognition(None, [ELVES_EN, RING], 0.2))
        self.assertEqual([LLANOWAR, SOL_RING], [entry.oracle_id for entry in result.candidates])
        self.assertEqual("en", result.candidates[0].lang)

    def test_a_card_in_view_is_read_once(self):
        reader = FakeReader("Elfen von Llanowar")
        check = NameCheck(reader, min_margin=0.05, min_similarity=0.75)
        for _ in range(4):
            check.refine(self.session, Recognition(None, [ELVES_EN, RING], 0.01), IMAGE)
        self.assertEqual(1, reader.reads)

    def test_an_empty_read_is_tried_again(self):
        reader = FakeReader("")
        check = NameCheck(reader, min_margin=0.05, min_similarity=0.75)
        for _ in range(2):
            check.refine(self.session, Recognition(None, [ELVES_EN, RING], 0.01), IMAGE)
        self.assertEqual(2, reader.reads)

    def test_a_read_is_reused_only_for_the_card_it_was_read_for(self):
        reader = FakeReader("Elfen von Llanowar")
        check = NameCheck(reader, min_margin=0.05, min_similarity=0.75)
        check.refine(self.session, Recognition(None, [ELVES_EN, RING], 0.01), IMAGE)
        check.refine(self.session, Recognition(None, [RING, ELVES_EN], 0.01), IMAGE)
        self.assertEqual(2, reader.reads)

    def test_the_candidates_names_count_however_many_names_look_alike(self):
        now = datetime.now(UTC)
        self.session.add_all(Card(oracle_id=str(uuid.uuid4()), name=f"Llanowar Elves {index}", layout="normal",
                                  mana_cost="", mana_value=0, type_line="Creature", oracle_text="", colors=[],
                                  color_identity=[], keywords=[], produced_mana=[], legalities={}, edhrec_rank=None,
                                  updated_at=now) for index in range(120))
        self.session.flush()
        match = match_name(self.session, "Llanowar Elves", [LLANOWAR])
        self.assertEqual((LLANOWAR, 1.0), (match.oracle_id, match.similarity))

    def test_an_unclear_name_leaves_the_result(self):
        original = Recognition(None, [ELVES_EN, RING], 0.01)
        result = self.refine("xqzv", original)[0]
        self.assertEqual((original.candidates, original.margin), (result.candidates, result.margin))
        self.assertEqual(("xqzv", 0.9, None), (result.read_name, result.read_confidence, result.name_similarity))
