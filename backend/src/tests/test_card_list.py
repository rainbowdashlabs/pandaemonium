import tempfile
import unittest
from pathlib import Path

from db.engine import SessionFactory
from services.card_data import sync_cards
from services.card_list import CardMatcher, ListLine, parse_csv, parse_list, parse_text
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import DELVER, SOL_RING, FakeScryfall

MANABOX = (
    "Name,Set code,Set name,Collector number,Foil,Rarity,Quantity,ManaBox ID,Scryfall ID,Purchase price,Misprint,"
    "Altered,Condition,Language,Purchase price currency\n"
    "Sol Ring,c21,Commander 2021,263,normal,uncommon,2,1,11111111-1111-1111-1111-111111111111,1.0,false,false,"
    "near_mint,en,EUR\n"
    "Llanowar Elves,m19,Core Set 2019,314,foil,common,1,2,,0.5,false,false,near_mint,en,EUR\n"
)
MOXFIELD = (
    '"Count","Tradelist Count","Name","Edition","Condition","Language","Foil","Tags","Last Modified",'
    '"Collector Number","Alter","Proxy","Purchase Price"\n'
    '"3","0","Delver of Secrets","isd","Near Mint","English","","","2024-01-01","51","False","False",""\n'
)


class ParseTest(unittest.TestCase):
    def test_manabox_csv(self):
        lines = parse_list(MANABOX)
        self.assertEqual(2, len(lines))
        self.assertEqual(ListLine(name="Sol Ring", quantity=2, scryfall_id="11111111-1111-1111-1111-111111111111",
                                  set_code="c21", collector_number="263", foil=False), lines[0])
        self.assertTrue(lines[1].foil)

    def test_moxfield_csv(self):
        line = parse_list(MOXFIELD)[0]
        self.assertEqual(("Delver of Secrets", 3, "isd", "51"),
                         (line.name, line.quantity, line.set_code, line.collector_number))

    def test_semicolon_csv_without_quantity_counts_one_each(self):
        lines = parse_csv("Name;Set\nSol Ring;c21\n")
        self.assertEqual([("Sol Ring", 1)], [(line.name, line.quantity) for line in lines])

    def test_csv_without_name_column_is_refused(self):
        with self.assertRaises(ValueError):
            parse_csv("Foo,Bar\n1,2\n")

    def test_text_list(self):
        lines = parse_text(
            "// My deck\nCommander\n1 Sol Ring (C21) 263\n4x Lightning Bolt\nDelver of Secrets\n\nSideboard:\n"
            "2 Llanowar Elves (M19) 314 *F*\n")
        self.assertEqual([("Sol Ring", 1, "c21", "263", False), ("Lightning Bolt", 4, None, None, False),
                          ("Delver of Secrets", 1, None, None, False), ("Llanowar Elves", 2, "m19", "314", True)],
                         [(line.name, line.quantity, line.set_code, line.collector_number, line.foil) for line in lines])

    def test_archidekt_categories_and_labels_are_dropped(self):
        line = parse_text("1x Sol Ring (c21) 263 *F* [Ramp] ^Have,#37d67a^\n")[0]
        self.assertEqual(("Sol Ring", "c21", "263", True), (line.name, line.set_code, line.collector_number, line.foil))

    def test_lines_with_quantity_zero_are_left_out(self):
        self.assertEqual(["Sol Ring"], [line.name for line in parse_list("Name,Quantity\nSol Ring,2\nCounterspell,0\n")])
        self.assertEqual([], parse_list("0 Sol Ring\n"))

    def test_an_overlong_csv_field_is_refused_as_unreadable(self):
        with self.assertRaises(ValueError) as raised:
            parse_csv('Name,Quantity\n"' + "x" * 200_000 + '",1\n')
        self.assertEqual("cardList.unreadable", str(raised.exception))

    def test_a_text_line_with_commas_is_not_taken_for_csv(self):
        self.assertEqual("Kozilek, Butcher of Truth", parse_list("1 Kozilek, Butcher of Truth\n")[0].name)


class MatchTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))

    def test_matches_by_id_printing_and_name_and_adds_up_duplicates(self):
        lines = [
            ListLine(name="ignored", scryfall_id="11111111-1111-1111-1111-111111111111", quantity=2),
            ListLine(name="Sol Ring", set_code="lea", collector_number="270"),
            ListLine(name="sol ring", quantity=3),
            ListLine(name="SOL RING"),
            ListLine(name="Delver of Secrets"),
            ListLine(name="Insectile Aberration"),
            ListLine(name="Black Lotus"),
            ListLine(name="", scryfall_id="not-a-uuid"),
            ListLine(name="", scryfall_id="-" * 36),
        ]
        result = CardMatcher(self.session).match(lines)
        found = sorted(((line.oracle_id, line.printing_id, line.quantity) for line in result.matched), key=str)
        self.assertEqual(sorted([
            (SOL_RING, "11111111-1111-1111-1111-111111111111", 2),
            (SOL_RING, "22222222-2222-2222-2222-222222222222", 1),
            (SOL_RING, None, 4),
            (DELVER, None, 1),
        ], key=str), found)
        self.assertEqual(["Insectile Aberration", "Black Lotus", "not-a-uuid", "-" * 36], result.unmatched)

    def test_huge_quantities_are_capped(self):
        result = CardMatcher(self.session).match([ListLine(name="Sol Ring", quantity=99_999_999_999),
                                                  ListLine(name="Sol Ring", quantity=5)])
        self.assertEqual([9999], [line.quantity for line in result.matched])
