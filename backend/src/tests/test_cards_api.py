import tempfile
import threading
from pathlib import Path

from sqlalchemy import func, select

import main
from db.cards import CardTag
from db.engine import SessionFactory
from db.users import Role
from services.card_data import sync_cards
from services.jobs import JobKind, JobRunner
from services.name_folding import fold
from tests.auth_client import app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from tests.recognition_fixtures import FakeEmbedder
from tests.scryfall_fixtures import DELVER, LLANOWAR, SOL_RING, FakeScryfall


class CardsApiTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as directory:
            sync_cards(SessionFactory, FakeScryfall().client(), Path(directory), ["en", "de"])
        with SessionFactory.begin() as session:
            session.add_all([CardTag(oracle_id=SOL_RING, tag="ramp"), CardTag(oracle_id=LLANOWAR, tag="ramp"),
                             CardTag(oracle_id=LLANOWAR, tag="retired")])
        make_user("alice")
        self.client = signed_in("alice")

    def tearDown(self):
        self.client.close()
        super().tearDown()

    def names(self, **params) -> list[str]:
        response = self.client.get("/api/cards", params=params)
        self.assertEqual(200, response.status_code, response.text)
        return [card["name"] for card in response.json()["cards"]]

    def test_search_needs_a_session(self):
        with app_client() as anonymous:
            self.assertEqual(401, anonymous.get("/api/cards").status_code)
            self.assertEqual(401, anonymous.get(f"/api/cards/{SOL_RING}").status_code)
            self.assertEqual(401, anonymous.get("/api/tags").status_code)
            self.assertEqual(401, anonymous.get("/api/admin/card-data").status_code)

    def test_cards_are_found_by_their_german_name(self):
        self.assertEqual(["Llanowar Elves"], self.names(q="elfen von"))
        found = self.client.get("/api/cards", params={"q": "elfen von"}).json()["cards"][0]
        self.assertEqual("Elfen von Llanowar", found["printed_name"])
        self.assertIsNone(self.client.get("/api/cards", params={"q": "llanowar"}).json()["cards"][0]["printed_name"])
        self.assertEqual("Delver of Secrets // Insectile Aberration", self.names(q="geheimnissucher")[0])
        self.assertEqual(["Delver of Secrets // Insectile Aberration"], self.names(q="geheimnis"))
        self.assertEqual([], self.names(q="ソル"))
        self.assertEqual([], self.names(q="ge"))

    def test_name_search_puts_exact_and_prefix_matches_first(self):
        self.assertEqual(["Llanowar Elves"], self.names(q="elves"))
        self.assertEqual("Sol Ring", self.names(q="s")[0])
        self.assertEqual("Sol Ring", self.names(q="sol ring")[0])

    def test_words_match_in_any_order_partly_and_folded(self):
        self.assertEqual(["Llanowar Elves"], self.names(q="elfen llan"))
        self.assertEqual(["Llanowar Elves"], self.names(q="llan elfen"))
        self.assertEqual(["Llanowar Elves"], self.names(q="VÖN Elfen"))
        self.assertEqual(["Llanowar Elves"], self.names(q="elv lla"))
        self.assertEqual(["Delver of Secrets // Insectile Aberration"], self.names(q="secr delv"))
        self.assertEqual([], self.names(q="elfen ring"))

    def test_the_database_folds_names_as_the_search_folds_words(self):
        samples = ["Ungezähmter Hunger", "UNGEZAEHMTER", "Straße", "Éowyn, Lady of Rohan", "Lim-Dûl's Vault", "Jötun Grunt"]
        with SessionFactory() as session:
            folded = [session.scalar(select(func.fold_name(sample))) for sample in samples]
        self.assertEqual([fold(sample) for sample in samples], folded)
        self.assertEqual(fold("ungezaehmt"), fold("Ungezähmt"))

    def test_like_wildcards_are_matched_literally(self):
        self.assertEqual([], self.names(q="%"))
        self.assertEqual([], self.names(q="_"))

    def test_identity_and_tag_filters(self):
        self.assertEqual(["Sol Ring"], self.names(identity="C"))
        self.assertEqual(["Elf Warrior", "Llanowar Elves", "Sol Ring"], self.names(identity="g"))
        self.assertEqual(["Llanowar Elves", "Sol Ring"], self.names(tag="ramp"))
        self.assertEqual(["Llanowar Elves"], self.names(tag="ramp", identity="WUBRG", q="elv"))
        self.assertEqual(422, self.client.get("/api/cards", params={"identity": "X"}).status_code)
        self.assertEqual(4, len(self.names(identity="")))
        self.assertEqual(["Elf Warrior"], self.names(q="warrior"))
        self.assertEqual([], self.names(q="warrior", playable="true"))

    def test_paging_reports_the_total(self):
        page = self.client.get("/api/cards", params={"limit": 1, "offset": 1}).json()
        self.assertEqual(4, page["total"])
        self.assertEqual(1, len(page["cards"]))

    def test_detail_has_catalogue_tags_and_printings_newest_first(self):
        detail = self.client.get(f"/api/cards/{LLANOWAR}").json()
        self.assertEqual(["ramp"], detail["tags"])
        sol = self.client.get(f"/api/cards/{SOL_RING}").json()
        self.assertEqual(["c21", "lea"], [printing["set_code"] for printing in sol["printings"]])
        self.assertEqual([(1.5, 3.0, 1.8, None), (900.0, None, None, None)],
                         [(printing["price_eur"], printing["price_eur_foil"], printing["price_usd"], printing["price_usd_foil"])
                          for printing in sol["printings"]])
        self.assertEqual(1.5, sol["price_eur"])
        self.assertEqual([("en", None), ("de", "Elfen von Llanowar")],
                         [(printing["lang"], printing["printed_name"]) for printing in detail["printings"]])
        self.assertEqual("{T}: Add {C}{C}.", sol["oracle_text"])
        self.assertEqual(404, self.client.get("/api/cards/not-a-uuid").status_code)
        self.assertEqual(404, self.client.get("/api/cards/00000000-0000-0000-0000-000000000000").status_code)
        self.assertEqual(DELVER, self.client.get(f"/api/cards/{DELVER.upper()}").json()["oracle_id"])

    def test_tags_list_the_catalogue_with_counts(self):
        tags = {tag["name"]: tag for tag in self.client.get("/api/tags").json()}
        self.assertEqual(2, tags["ramp"]["cards"])
        self.assertEqual("role", tags["ramp"]["kind"])
        self.assertEqual(0, tags["tokens"]["cards"])
        self.assertNotIn("retired", tags)


class CardDataAdminTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        main.app.state.embedder = FakeEmbedder()
        main.app.state.job_runner = JobRunner(SessionFactory, {
            JobKind.CARDS: lambda: self.calls.append("cards") or {"cards": 3},
            JobKind.TAGS: lambda: self.calls.append("tags") or {"ramp": 2},
        })
        make_user("root", Role.ADMIN)
        make_user("bob")

    def test_admins_see_the_status_and_start_jobs(self):
        with signed_in("root") as admin:
            self.assertEqual("cardData.cardsFirst", admin.post("/api/admin/card-data/tags").json()["detail"])
            self.assertEqual(202, admin.post("/api/admin/card-data/cards").status_code)
            main.app.state.job_runner.join(JobKind.CARDS)
            self.assertEqual(202, admin.post("/api/admin/card-data/tags").status_code)
            main.app.state.job_runner.join(JobKind.TAGS)
            status = admin.get("/api/admin/card-data").json()
            self.assertEqual(422, admin.post("/api/admin/card-data/everything").status_code)
        self.assertEqual(["cards", "tags"], self.calls)
        jobs = {job["kind"]: job for job in status["jobs"]}
        self.assertEqual("succeeded", jobs["cards"]["last_run"]["status"])
        self.assertEqual({"cards": 3}, jobs["cards"]["last_run"]["counts"])
        self.assertIsNone(jobs["cards"]["last_run"]["error"])
        self.assertFalse(jobs["tags"]["running"])
        self.assertEqual(0, status["cards"])

    def test_a_second_job_waits_for_the_running_one(self):
        release = threading.Event()
        main.app.state.job_runner = JobRunner(SessionFactory, {
            JobKind.CARDS: lambda: {"waited": int(release.wait(5))}, JobKind.TAGS: lambda: {}})
        with signed_in("root") as admin:
            self.assertEqual(202, admin.post("/api/admin/card-data/cards").status_code)
            self.assertEqual("cardData.running", admin.post("/api/admin/card-data/cards").json()["detail"])
            release.set()
            main.app.state.job_runner.join(JobKind.CARDS)

    def test_users_cannot_reach_card_data_admin(self):
        with signed_in("bob") as bob:
            self.assertEqual(403, bob.get("/api/admin/card-data").status_code)
            self.assertEqual(403, bob.post("/api/admin/card-data/cards").status_code)
