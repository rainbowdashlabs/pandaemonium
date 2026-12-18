import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import httpx

import main
from db.engine import SessionFactory
from services.card_data import sync_cards
from services.combos import ComboCard, ComboError, ComboFinder
from tests.auth_client import make_user, signed_in
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import LLANOWAR, SOL_RING, FakeScryfall

MONOLITH = "6b8cf2a0-b045-4d91-9d91-c602d40c6237"


def variant(variant_id: str, cards: list[tuple[str, str]], result: str, popularity: int = 0) -> dict:
    return {"id": variant_id, "uses": [{"card": {"oracleId": oracle_id, "name": name}} for oracle_id, name in cards],
            "produces": [{"feature": {"name": result}}], "description": "Tap, untap, repeat.", "popularity": popularity}


ANSWER = {"results": {
    "identity": "G",
    "included": [variant("1-2", [(SOL_RING, "Sol Ring"), (LLANOWAR, "Llanowar Elves")], "Infinite mana")],
    "almostIncluded": [variant("3-4", [(SOL_RING, "Sol Ring"), (MONOLITH, "Basalt Monolith")], "Infinite colorless mana", 5)],
    "almostIncludedByAddingColors": [variant("5-6", [(SOL_RING, "Sol Ring")], "Off colour")],
}}


class FakeSpellbook:
    """Answers find-my-combos with ANSWER, or with a failure."""

    def __init__(self, status: int = 200):
        self.status = status
        self.requests: list[httpx.Request] = []

    def client(self) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.status, json=ANSWER if self.status == 200 else {"detail": "down"})
        return httpx.Client(transport=httpx.MockTransport(handler))


class ComboFinderTest(unittest.TestCase):
    def test_holds_and_almost_holds_with_the_missing_card(self):
        spellbook = FakeSpellbook()
        finder = ComboFinder(spellbook.client(), min_interval=0)
        report = finder.find([], [ComboCard(SOL_RING, "Sol Ring"), ComboCard(LLANOWAR, "Llanowar Elves")])
        self.assertEqual(["Infinite mana"], report.included[0].results)
        self.assertEqual([], report.included[0].missing)
        self.assertEqual([ComboCard(MONOLITH, "Basalt Monolith")], report.almost[0].missing)
        self.assertEqual(1, len(report.almost))
        self.assertEqual("https://commanderspellbook.com/combo/3-4/", report.almost[0].link)
        body = json.loads(spellbook.requests[0].content)
        self.assertEqual({"commanders": [], "main": [{"card": "Sol Ring", "quantity": 1}, {"card": "Llanowar Elves", "quantity": 1}]}, body)

    def test_answers_are_kept_per_card_list(self):
        spellbook = FakeSpellbook()
        finder = ComboFinder(spellbook.client(), min_interval=0)
        cards = [ComboCard(SOL_RING, "Sol Ring")]
        finder.find([], cards)
        finder.find([], list(reversed(cards)))
        finder.find([], [*cards, ComboCard(LLANOWAR, "Llanowar Elves")])
        self.assertEqual(2, len(spellbook.requests))

    def test_requests_keep_their_distance(self):
        waits = []
        finder = ComboFinder(FakeSpellbook().client(), min_interval=1.0, clock=lambda: 100.0, sleep=waits.append)
        finder.find([], [ComboCard(SOL_RING, "Sol Ring")])
        finder.find([], [ComboCard(LLANOWAR, "Llanowar Elves")])
        self.assertEqual([1.0], waits)

    def test_a_failing_spellbook_raises_and_is_not_asked_again_at_once(self):
        now = [100.0]
        spellbook = FakeSpellbook(503)
        finder = ComboFinder(spellbook.client(), min_interval=0, clock=lambda: now[0])
        for _ in range(2):
            with self.assertRaises(ComboError):
                finder.find([], [ComboCard(SOL_RING, "Sol Ring")])
        self.assertEqual(1, len(spellbook.requests))
        now[0] += 61
        with self.assertRaises(ComboError):
            finder.find([], [ComboCard(SOL_RING, "Sol Ring")])
        self.assertEqual(2, len(spellbook.requests))

    def test_a_cached_list_answers_while_another_request_is_out(self):
        spellbook = FakeSpellbook()
        finder = ComboFinder(spellbook.client(), min_interval=0)
        cards = [ComboCard(SOL_RING, "Sol Ring")]
        finder.find([], cards)
        started = threading.Event()
        release = threading.Event()

        def slow(*args, **kwargs):
            started.set()
            release.wait(5)
            raise ComboError("slow")

        with mock.patch.object(finder, "_ask", side_effect=slow):
            worker = threading.Thread(target=lambda: self.assertRaises(ComboError, finder.find, [], [ComboCard(LLANOWAR, "Llanowar Elves")]))
            worker.start()
            started.wait(5)
            self.assertEqual(1, len(finder.find([], cards).included))
            release.set()
            worker.join(5)

    def test_the_cache_keeps_the_newest_answers_only(self):
        spellbook = FakeSpellbook()
        finder = ComboFinder(spellbook.client(), min_interval=0)
        with mock.patch("services.combos.CACHE_ENTRIES", 2):
            for name in ("A", "B", "C"):
                finder.find([], [ComboCard(None, name)])
            finder.find([], [ComboCard(None, "C")])
            finder.find([], [ComboCard(None, "A")])
        self.assertEqual(4, len(spellbook.requests))

    def test_cards_without_an_oracle_id_compare_by_name(self):
        answer = {"results": {"included": [], "almostIncluded": [
            {"id": "9", "uses": [{"card": {"name": "Sol Ring"}}, {"card": {"name": "Unknown Card"}}], "produces": []}]}}
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=answer)))
        report = ComboFinder(client, min_interval=0).find([], [ComboCard(SOL_RING, "Sol Ring")])
        self.assertEqual(["Unknown Card"], [card.name for card in report.almost[0].missing])


class DeckCombosTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))
        make_user("alice")
        make_user("bob")
        self.alice = signed_in("alice")
        self.deck = self.alice.post("/api/decks", json={"name": "Elves", "format": "commander"}).json()["id"]
        for oracle_id in (SOL_RING, LLANOWAR):
            self.alice.put(f"/api/decks/{self.deck}/cards", json={"oracle_id": oracle_id, "board": "main", "delta": 1})

    def tearDown(self):
        self.alice.close()
        super().tearDown()

    def test_the_deck_shows_its_combos_and_what_one_card_would_add(self):
        with mock.patch.object(main.app.state, "combo_finder", ComboFinder(FakeSpellbook().client(), min_interval=0), create=True):
            combos = self.alice.get(f"/api/decks/{self.deck}/combos").json()
        self.assertTrue(combos["available"])
        self.assertEqual([["Sol Ring", "Llanowar Elves"]], [[card["name"] for card in combo["cards"]] for combo in combos["included"]])
        self.assertEqual([[(MONOLITH, 0)]], [[(card["oracle_id"], card["owned"]) for card in combo["missing"]]
                                             for combo in combos["almost"]])

    def test_without_spellbook_combos_are_unavailable_and_foreign_decks_hidden(self):
        with mock.patch.object(main.app.state, "combo_finder", ComboFinder(FakeSpellbook(503).client(), min_interval=0), create=True):
            self.assertEqual({"available": False, "included": [], "almost": []},
                             self.alice.get(f"/api/decks/{self.deck}/combos").json())
        with mock.patch.object(main.app.state, "combo_finder", None, create=True):
            self.assertFalse(self.alice.get(f"/api/decks/{self.deck}/combos").json()["available"])
        bob = signed_in("bob")
        self.assertEqual(404, bob.get(f"/api/decks/{self.deck}/combos").status_code)
        bob.close()
