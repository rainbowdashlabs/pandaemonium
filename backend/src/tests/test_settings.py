import unittest

from web.settings import Settings


class SettingsTest(unittest.TestCase):
    def test_languages_always_hold_english_and_ignore_blanks_and_case(self):
        self.assertEqual(["de", "en"], Settings(card_languages=" DE, ,").languages)
        self.assertEqual(["en"], Settings(card_languages="").languages)
        self.assertEqual(["de", "en", "fr"], Settings(card_languages="fr,en,de").languages)
