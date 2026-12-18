import unittest

from db.cards import Card
from services.deck_rules import DeckLine, can_be_commander, check_deck, copy_limit, is_commander_pair, other_formats
from services.decks import export_name


def card(name: str, type_line: str = "Instant", identity: tuple[str, ...] = (), text: str = "",
         keywords: tuple[str, ...] = (), legal: str = "legal") -> Card:
    return Card(oracle_id=name, name=name, type_line=type_line, color_identity=list(identity), oracle_text=text,
                keywords=list(keywords), legalities={format_name: legal for format_name in
                                                     ("commander", "modern", "vintage", "standard")})


def codes(issues) -> list[str]:
    return [issue.code for issue in issues]


ATRAXA = card("Atraxa", "Legendary Creature — Phyrexian Angel", ("W", "U", "B", "G"))
FOREST = card("Forest", "Basic Land — Forest", ("G",))
BOLT = card("Lightning Bolt", identity=("R",))


def filler(count: int, identity=("G",)) -> list[DeckLine]:
    return [DeckLine(card(f"Card {index}", identity=identity), "main", 1) for index in range(count)]


class DeckRulesTest(unittest.TestCase):
    def test_a_valid_commander_deck(self):
        lines = [DeckLine(ATRAXA, "commander", 1), DeckLine(FOREST, "main", 30), *filler(69)]
        self.assertEqual([], check_deck("commander", lines))

    def test_commander_size_singleton_and_identity(self):
        lines = [DeckLine(ATRAXA, "commander", 1), DeckLine(BOLT, "main", 2), *filler(10)]
        issues = check_deck("commander", lines)
        self.assertEqual(["deck.size.exact", "deck.copies", "deck.identity"], codes(issues))
        self.assertEqual({"expected": 100, "actual": 13}, issues[0].params)
        self.assertEqual({"card": "Lightning Bolt", "colors": "R"}, issues[2].params)

    def test_commanders_must_exist_be_legal_and_pair(self):
        self.assertEqual(["deck.commanderMissing"], codes(check_deck("commander", filler(100))))
        bear = card("Bear", "Creature — Bear", ("G",))
        self.assertIn("deck.commanderInvalid", codes(check_deck("commander", [DeckLine(bear, "commander", 1)])))
        second = card("Other", "Legendary Creature — Elf", ("G",))
        self.assertIn("deck.commanderCount",
                      codes(check_deck("commander", [DeckLine(ATRAXA, "commander", 1), DeckLine(second, "commander", 1)])))

    def test_partners_backgrounds_and_text_commanders(self):
        a = card("Thrasios", "Legendary Creature — Merfolk", ("G", "U"), text="Partner (You can have two commanders.)",
                 keywords=("Partner",))
        b = card("Tymna", "Legendary Creature — Human", ("W", "B"), text="Lifelink\nPartner (You can have two commanders.)",
                 keywords=("Lifelink", "Partner"))
        self.assertTrue(is_commander_pair(a, b))
        leader = card("Wilson", "Legendary Creature — Bear", ("G",), text="Choose a Background (You can have a Background as a second commander.)")
        background = card("Raised by Giants", "Legendary Enchantment — Background", ("G",))
        self.assertTrue(is_commander_pair(background, leader))
        self.assertFalse(is_commander_pair(a, leader))
        self.assertTrue(can_be_commander(card("Grist", "Legendary Planeswalker — Grist", text="Grist can be your commander.")))

    def test_partner_with_pairs_only_with_the_named_card(self):
        pir = card("Pir, Imaginative Rascal", "Legendary Creature — Human", ("G",),
                   text="Partner with Toothy, Imaginary Friend (When this creature enters, target player may put Toothy into their hand.)",
                   keywords=("Partner with", "Partner"))
        toothy = card("Toothy, Imaginary Friend", "Legendary Creature — Illusion", ("U",),
                      text="Partner with Pir, Imaginative Rascal (When this creature enters, ...)", keywords=("Partner with", "Partner"))
        tymna = card("Tymna", "Legendary Creature — Human", ("W", "B"), text="Partner (You can have two commanders.)")
        self.assertTrue(is_commander_pair(pir, toothy))
        self.assertFalse(is_commander_pair(pir, tymna))

    def test_restricted_partners_friends_forever_and_doctors(self):
        survivor = card("Will", "Legendary Creature — Human", text="Partner—Survivors (You can have two commanders if both have this ability.)")
        other_survivor = card("Max", "Legendary Creature — Human", text="Partner—Survivors (You can have two commanders if both have this ability.)")
        plain = card("Tymna", "Legendary Creature — Human", text="Partner (You can have two commanders.)")
        self.assertTrue(is_commander_pair(survivor, other_survivor))
        self.assertFalse(is_commander_pair(survivor, plain))
        friend = card("Cecily", "Legendary Creature — Human", text="Friends forever (You can have two commanders if both have friends forever.)")
        self.assertTrue(is_commander_pair(friend, card("Dustin", "Legendary Creature — Human", text="Friends forever (...)")))
        companion = card("Rose Tyler", "Legendary Creature — Human", text="Doctor's companion (You can have two commanders if the other is the Doctor.)")
        doctor = card("The Tenth Doctor", "Legendary Creature — Time Lord Doctor")
        self.assertTrue(is_commander_pair(doctor, companion))

    def test_a_background_pair_is_a_valid_command_zone(self):
        leader = card("Wilson", "Legendary Creature — Bear", ("G",), text="Choose a Background (You can have a Background as a second commander.)")
        background = card("Raised by Giants", "Legendary Enchantment — Background", ("G",))
        lines = [DeckLine(leader, "commander", 1), DeckLine(background, "commander", 1), DeckLine(FOREST, "main", 30),
                 *filler(68)]
        self.assertEqual([], check_deck("commander", lines))
        self.assertIn("deck.commanderInvalid", codes(check_deck("commander", [DeckLine(background, "commander", 1), *filler(99)])))

    def test_a_companion_may_wait_in_a_commander_sideboard(self):
        lurrus = card("Lurrus", "Legendary Creature — Cat Nightmare", ("W",), keywords=("Lifelink", "Companion"))
        deck = [DeckLine(ATRAXA, "commander", 1), DeckLine(FOREST, "main", 30), *filler(69)]
        self.assertEqual([], check_deck("commander", [*deck, DeckLine(lurrus, "side", 1)]))
        self.assertIn("deck.sideboard", codes(check_deck("commander", [*deck, DeckLine(lurrus, "side", 1),
                                                                        DeckLine(BOLT, "side", 1)])))

    def test_constructed_minimum_copies_sideboard_and_legality(self):
        lines = [DeckLine(BOLT, "main", 5), *filler(50), DeckLine(card("Side"), "side", 16),
                 DeckLine(card("Banned", legal="banned"), "main", 1), DeckLine(card("Old", legal="not_legal"), "maybe", 1)]
        self.assertEqual(["deck.size.minimum", "deck.sideboard", "deck.banned", "deck.copies", "deck.copies"],
                         codes(check_deck("modern", lines)))

    def test_restricted_cards_allow_one_copy(self):
        lotus = card("Black Lotus", "Artifact", legal="restricted")
        self.assertIn("deck.copies", codes(check_deck("vintage", [DeckLine(lotus, "main", 2), *filler(60)])))
        self.assertEqual([], check_deck("vintage", [DeckLine(lotus, "main", 1), *filler(60)]))

    def test_copy_limits_of_basic_lands_and_cards_that_allow_more(self):
        self.assertIsNone(copy_limit(FOREST, 1))
        self.assertIsNone(copy_limit(card("Relentless Rats", text="A deck can have any number of cards named Relentless Rats."), 1))
        self.assertEqual(7, copy_limit(card("Seven Dwarves", text="A deck can have up to seven cards named Seven Dwarves."), 1))
        self.assertEqual(4, copy_limit(BOLT, 4))

    def test_commanders_in_a_constructed_deck_are_flagged(self):
        self.assertIn("deck.commanderInFormat", codes(check_deck("modern", [DeckLine(ATRAXA, "commander", 1), *filler(60)])))


class OtherFormatsTest(unittest.TestCase):
    def test_a_constructed_deck_is_checked_against_the_other_constructed_formats_fewest_issues_first(self):
        old_card = Card(oracle_id="Old", name="Old", type_line="Instant", color_identity=[], oracle_text="", keywords=[],
                        legalities={"vintage": "legal", "legacy": "legal", "modern": "not_legal"})
        lines = [DeckLine(old_card, "main", 4), *filler(56)]
        fits = other_formats("modern", lines)
        names = [name for name, _ in fits]
        self.assertNotIn("modern", names)
        self.assertNotIn("commander", names)
        self.assertEqual({"standard", "pioneer", "legacy", "vintage", "pauper"}, set(names))
        self.assertEqual("vintage", names[0])
        self.assertEqual([], fits[0][1])
        self.assertEqual([len(issues) for _, issues in fits], sorted(len(issues) for _, issues in fits))

    def test_a_commander_deck_has_no_other_format_of_its_kind(self):
        self.assertEqual([], other_formats("commander", [DeckLine(ATRAXA, "commander", 1), *filler(10)]))


class ExportNameTest(unittest.TestCase):
    def test_split_cards_keep_both_halves_double_faced_cards_their_front(self):
        self.assertEqual("Fire // Ice", export_name(Card(name="Fire // Ice", layout="split")))
        self.assertEqual("Delver of Secrets", export_name(Card(name="Delver of Secrets // Insectile Aberration",
                                                               layout="transform")))
