import tempfile
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

import httpx

from sqlalchemy import select

from db.cards import Card, CardTag, Printing, SyncRun
from db.engine import SessionFactory
from services import tag_sync
from services.card_data import sync_cards
from services.card_import import ImplausibleImport, card_row, import_cards, import_printings
from services.jobs import JobKind, JobRunner, RunStatus
from services.scryfall import Scryfall
from services.tag_catalogue import TagDefinition, TagKind
from tests.database import DatabaseTestCase
from tests.scryfall_fixtures import (ARENA_ONLY, DELVER, GERMAN_DELVER, GERMAN_ELVES, LLANOWAR, PLAYTEST, SOL_RING,
                                     TOKEN, FakeScryfall, oracle_entries, printing_entries)


class CardImportTest(DatabaseTestCase):
    def import_all(self, fake: FakeScryfall | None = None) -> str:
        with tempfile.TemporaryDirectory() as directory:
            return sync_cards(SessionFactory, (fake or FakeScryfall()).client(), Path(directory))

    def test_sync_imports_playable_cards_and_paper_printings_of_known_cards(self):
        fake = FakeScryfall()
        self.assertEqual({"cards": 3, "printings": 4}, self.import_all(fake))
        self.assertTrue(all(request.headers["user-agent"] == "Pandaemonium/1.0" for request in fake.requests))
        cards = {card.oracle_id: card for card in self.session.scalars(select(Card))}
        self.assertEqual({SOL_RING, LLANOWAR, DELVER}, set(cards))
        self.assertNotIn(TOKEN, cards)
        self.assertNotIn(PLAYTEST, cards)
        self.assertNotIn(ARENA_ONLY, cards)
        self.assertEqual("Sol Ring", cards[SOL_RING].name)
        self.assertEqual(1.0, cards[SOL_RING].mana_value)
        printings = self.session.scalars(select(Printing.set_code).order_by(Printing.set_code)).all()
        self.assertEqual(["c21", "isd", "lea", "m19"], printings)

    def test_further_languages_import_their_printings_with_printed_names(self):
        with tempfile.TemporaryDirectory() as directory:
            result = sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        self.assertEqual({"cards": 3, "printings": 6}, result)
        rows = self.session.execute(select(Printing.scryfall_id, Printing.lang, Printing.printed_name)
                                    .where(Printing.lang != "en")).all()
        self.assertEqual({(GERMAN_ELVES, "de", "Elfen von Llanowar"),
                          (GERMAN_DELVER, "de", "Geheimnissucher // Insektenartige Monstrosität")}, set(rows))
        english = self.session.scalars(select(Printing.printed_name).where(Printing.lang == "en")).all()
        self.assertEqual({None}, set(english))

    def test_dropping_a_language_removes_its_unused_printings(self):
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
            fake = FakeScryfall()
            self.assertEqual({"cards": 3, "printings": 4}, sync_cards(SessionFactory, fake.client(), Path(directory)))
        self.assertEqual({"en"}, set(self.session.scalars(select(Printing.lang))))
        self.assertTrue(any(request.url.path.startswith("/default") for request in fake.requests))
        self.assertFalse(any(request.url.path.startswith("/all") for request in fake.requests))

    def test_printings_without_a_scan_get_no_image(self):
        entries = printing_entries()
        entries[0]["image_status"] = "placeholder"
        import_cards(self.session, oracle_entries())
        import_printings(self.session, entries)
        images = dict(self.session.execute(select(Printing.scryfall_id, Printing.image_normal)).all())
        self.assertIsNone(images[entries[0]["id"]])
        self.assertIsNotNone(images[entries[1]["id"]])

    def test_printings_bring_their_prices_and_cards_the_cheapest(self):
        self.import_all()
        ring = self.session.get(Printing, "11111111-1111-1111-1111-111111111111")
        self.assertEqual((Decimal("1.50"), Decimal("3.00"), Decimal("1.80"), None),
                         (ring.price_eur, ring.price_eur_foil, ring.price_usd, ring.price_usd_foil))
        self.assertIsNone(self.session.get(Printing, "22222222-2222-2222-2222-222222222222").price_usd)
        self.assertEqual(Decimal("1.50"), self.session.get(Card, SOL_RING).price_eur)
        self.assertIsNone(self.session.get(Card, DELVER).price_eur)

    def test_german_printings_take_the_prices_of_their_english_twin(self):
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        german = self.session.get(Printing, GERMAN_ELVES)
        self.assertEqual((Decimal("0.20"), Decimal("0.80")), (german.price_eur, german.price_eur_foil))
        self.assertIsNone(self.session.get(Printing, GERMAN_DELVER).price_eur)

    def test_the_older_json_array_files_still_import(self):
        self.assertEqual({"cards": 3, "printings": 4}, self.import_all(FakeScryfall(json_lines=False)))

    def test_faces_are_joined(self):
        self.import_all()
        delver = self.session.get(Card, DELVER)
        self.assertEqual("{U}", delver.mana_cost)
        self.assertEqual("At the beginning of your upkeep, look.\n//\nFlying", delver.oracle_text)
        self.assertEqual(["U"], delver.colors)
        self.assertEqual("https://img/delver.jpg", delver.image_normal)

    def test_importing_again_updates_instead_of_duplicating(self):
        self.import_all()
        changed = oracle_entries()
        changed[0]["edhrec_rank"] = 7
        with SessionFactory.begin() as session:
            import_cards(session, changed + changed[:1])
        self.session.expire_all()
        self.assertEqual(7, self.session.get(Card, SOL_RING).edhrec_rank)
        self.assertEqual({SOL_RING, LLANOWAR, DELVER, ARENA_ONLY}, set(self.session.scalars(select(Card.oracle_id))))

    def test_cards_missing_from_a_new_import_are_removed_with_their_printings(self):
        self.import_all()
        with SessionFactory.begin() as session:
            import_cards(session, [entry for entry in oracle_entries() if entry.get("oracle_id") != SOL_RING],
                         min_share=0)
        self.session.expire_all()
        self.assertIsNone(self.session.get(Card, SOL_RING))
        self.assertEqual([], self.session.scalars(select(Printing).where(Printing.oracle_id == SOL_RING)).all())

    def test_an_empty_or_much_smaller_import_fails_and_keeps_everything(self):
        self.import_all()
        for entries in ([], oracle_entries()[:1]):
            with self.assertRaises(ImplausibleImport), SessionFactory.begin() as session:
                import_cards(session, entries)
        with self.assertRaises(ImplausibleImport), SessionFactory.begin() as session:
            import_printings(session, printing_entries()[:1])
        self.session.expire_all()
        self.assertEqual(3, len(self.session.scalars(select(Card)).all()))
        self.assertEqual(4, len(self.session.scalars(select(Printing)).all()))

    def test_printings_missing_from_a_new_import_are_removed(self):
        self.import_all()
        with SessionFactory.begin() as session:
            import_printings(session, [entry for entry in printing_entries() if not entry["id"].startswith("2")],
                             min_share=0)
        self.session.expire_all()
        self.assertEqual(["c21", "isd", "m19"],
                         self.session.scalars(select(Printing.set_code).order_by(Printing.set_code)).all())

    def test_card_row_keeps_only_single_letter_mana(self):
        entry = dict(oracle_entries()[0], produced_mana=["C", "WU"])
        self.assertEqual(["C"], card_row(entry, None)["produced_mana"])


class TagSyncTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory))

    def test_tags_follow_the_searches_and_ignore_unknown_cards(self):
        catalogue = (TagDefinition("ramp", TagKind.ROLE, "otag:ramp"),
                     TagDefinition("evasion", TagKind.MECHANIC, "kw:flying"))
        fake = FakeScryfall({"otag:ramp": [SOL_RING, LLANOWAR, TOKEN], "kw:flying": [DELVER]})
        with SessionFactory.begin() as session:
            session.add(CardTag(oracle_id=SOL_RING, tag="retired"))
        with mock.patch.object(tag_sync, "CATALOGUE", catalogue):
            summary = tag_sync.sync_tags(SessionFactory, fake.client())
        self.assertEqual({"ramp": 2, "evasion": 1}, summary)
        rows = self.session.execute(select(CardTag.tag, CardTag.oracle_id).order_by(CardTag.tag, CardTag.oracle_id)).all()
        self.assertEqual(sorted([("evasion", DELVER), ("ramp", SOL_RING), ("ramp", LLANOWAR)]), sorted(rows))
        self.assertEqual(2, sum(1 for request in fake.requests if request.url.params.get("q") == "otag:ramp"
                                or "page=2" in str(request.url)))

    def test_requests_keep_their_distance(self):
        slept = []
        client = Scryfall(httpx.Client(transport=httpx.MockTransport(FakeScryfall().handler)), min_interval=0.5,
                          sleep=slept.append)
        client.bulk_download_uri("oracle_cards")
        client.bulk_download_uri("oracle_cards")
        self.assertEqual(1, len(slept))
        self.assertGreater(slept[0], 0.3)

    def test_rate_limits_are_waited_out(self):
        fake = FakeScryfall({"otag:ramp": [SOL_RING]}, rate_limited=2)
        self.assertEqual([SOL_RING], list(fake.client().search_oracle_ids("otag:ramp")))
        self.assertEqual([7.0, 7.0], fake.slept)

    def test_a_search_still_limited_after_the_retries_fails(self):
        fake = FakeScryfall({"otag:ramp": [SOL_RING]}, rate_limited=10)
        with self.assertRaises(RuntimeError):
            list(fake.client().search_oracle_ids("otag:ramp"))

    def test_a_search_without_results_empties_the_tag(self):
        catalogue = (TagDefinition("ramp", TagKind.ROLE, "otag:ramp"),)
        with SessionFactory.begin() as session:
            session.add(CardTag(oracle_id=SOL_RING, tag="ramp"))
        with mock.patch.object(tag_sync, "CATALOGUE", catalogue):
            tag_sync.sync_tags(SessionFactory, FakeScryfall().client())
        self.assertEqual([], self.session.scalars(select(CardTag)).all())

    def test_a_failing_search_keeps_its_old_cards_and_the_other_tags_still_sync(self):
        catalogue = (TagDefinition("broken", TagKind.MECHANIC, "broken"),
                     TagDefinition("ramp", TagKind.ROLE, "otag:ramp"))
        with SessionFactory.begin() as session:
            session.add(CardTag(oracle_id=DELVER, tag="broken"))
        fake = FakeScryfall({"otag:ramp": [SOL_RING]}, failing={"broken"})
        with mock.patch.object(tag_sync, "CATALOGUE", catalogue), self.assertRaises(RuntimeError) as raised:
            tag_sync.sync_tags(SessionFactory, fake.client())
        self.assertIn("broken", str(raised.exception))
        self.assertEqual([("broken", DELVER), ("ramp", SOL_RING)],
                         self.session.execute(select(CardTag.tag, CardTag.oracle_id).order_by(CardTag.tag)).all())


class JobRunnerTest(DatabaseTestCase):
    def runner(self, cards=lambda: {}, tags=lambda: {}) -> JobRunner:
        return JobRunner(SessionFactory, {JobKind.CARDS: cards, JobKind.TAGS: tags})

    def runs(self) -> list[tuple[str, str, str]]:
        self.session.expire_all()
        return [(run.kind, run.status, run.detail) for run in self.session.scalars(select(SyncRun).order_by(SyncRun.id))]

    def test_runs_are_recorded_with_their_outcome(self):
        def broken():
            raise ValueError("no network")
        runner = self.runner(cards=lambda: {"cards": 3}, tags=broken)
        runner.start(JobKind.CARDS)
        runner.join(JobKind.CARDS)
        runner.start(JobKind.TAGS)
        runner.join(JobKind.TAGS)
        self.assertEqual([("cards", "succeeded", '{"cards": 3}'), ("tags", "failed", "ValueError: no network")], self.runs())
        self.assertIsNotNone(runner.last_success(JobKind.CARDS))
        self.assertIsNone(runner.last_success(JobKind.TAGS))

    def test_jobs_never_run_at_the_same_time(self):
        release = threading.Event()
        runner = self.runner(cards=lambda: {"waited": int(release.wait(5))})
        self.assertTrue(runner.start(JobKind.CARDS))
        self.assertFalse(runner.start(JobKind.CARDS))
        self.assertFalse(runner.start(JobKind.TAGS))
        release.set()
        runner.join(JobKind.CARDS)
        self.assertEqual(1, len(self.runs()))

    def test_interrupted_runs_are_marked_failed(self):
        with SessionFactory.begin() as session:
            session.add(SyncRun(kind="cards", status=RunStatus.RUNNING, started_at=datetime.now(UTC), detail=""))
        self.runner().recover()
        self.assertEqual([("cards", "failed", "Interrupted by a restart")], self.runs())

    def test_due_jobs_start_and_tags_wait_for_cards(self):
        runner = self.runner()
        intervals = {JobKind.CARDS: timedelta(hours=24), JobKind.TAGS: timedelta(hours=1)}
        self.assertEqual([], runner.start_due({JobKind.TAGS: timedelta(hours=1)}))
        self.assertEqual([JobKind.CARDS], runner.start_due(intervals))
        runner.join(JobKind.CARDS)
        self.assertEqual([JobKind.TAGS], runner.start_due(intervals))
        runner.join(JobKind.TAGS)
        self.assertEqual([], runner.start_due(intervals))
        self.assertEqual([], runner.start_due({JobKind.CARDS: timedelta(0)}))
