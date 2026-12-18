import gzip
import json

import httpx

from services.scryfall import Scryfall

SOL_RING = "6ad8011d-3471-4369-9d68-b264cc027487"
LLANOWAR = "68954295-54e3-4303-a6bc-fc4547a4e3a3"
DELVER = "18b7b1a4-37f8-4c1b-9a8b-8f2c3fbb8c1e"
TOKEN = "0e0c5a3c-7f1a-4b56-9a43-8a1d5f0c1c11"
PLAYTEST = "7a9e1f0d-2b3c-4d5e-8f60-718293a4b5c6"
ARENA_ONLY = "5c3d2e1f-0a9b-4c8d-9e7f-6a5b4c3d2e1f"


def oracle_entries() -> list[dict]:
    """Four oracle cards as Scryfall's bulk file holds them: a normal one, a creature, a transform card and a token."""
    return [
        {"oracle_id": SOL_RING, "name": "Sol Ring", "layout": "normal", "mana_cost": "{1}", "cmc": 1.0,
         "type_line": "Artifact", "oracle_text": "{T}: Add {C}{C}.", "colors": [], "color_identity": [],
         "keywords": [], "produced_mana": ["C"], "legalities": {"commander": "legal", "vintage": "restricted"},
         "edhrec_rank": 1, "image_uris": {"normal": "https://img/sol-normal.jpg", "art_crop": "https://img/sol-art.jpg"}},
        {"oracle_id": LLANOWAR, "name": "Llanowar Elves", "layout": "normal", "mana_cost": "{G}", "cmc": 1.0,
         "type_line": "Creature — Elf Druid", "oracle_text": "{T}: Add {G}.", "colors": ["G"],
         "color_identity": ["G"], "keywords": [], "produced_mana": ["G"], "legalities": {"commander": "legal"},
         "edhrec_rank": 40, "image_uris": {"normal": "https://img/elves.jpg", "art_crop": "https://img/elves-art.jpg"}},
        {"oracle_id": DELVER, "name": "Delver of Secrets // Insectile Aberration", "layout": "transform", "cmc": 1.0,
         "type_line": "Creature — Human Wizard // Creature — Human Insect", "color_identity": ["U"],
         "keywords": ["Flying", "Transform"], "legalities": {"commander": "legal"},
         "card_faces": [
             {"name": "Delver of Secrets", "mana_cost": "{U}", "oracle_text": "At the beginning of your upkeep, look.",
              "colors": ["U"], "image_uris": {"normal": "https://img/delver.jpg", "art_crop": "https://img/delver-art.jpg"}},
             {"name": "Insectile Aberration", "mana_cost": "", "oracle_text": "Flying", "colors": ["U"],
              "image_uris": {"normal": "https://img/insect.jpg"}},
         ]},
        {"oracle_id": TOKEN, "name": "Elf Warrior", "layout": "token", "type_line": "Token Creature — Elf Warrior",
         "color_identity": ["G"], "legalities": {}},
        {"oracle_id": ARENA_ONLY, "name": "A-Arena Card", "layout": "normal", "type_line": "Instant", "cmc": 2.0,
         "color_identity": ["R"], "legalities": {"alchemy": "legal", "commander": "not_legal"}},
        {"layout": "reversible_card", "name": "Sol Ring // Sol Ring",
         "card_faces": [{"oracle_id": SOL_RING, "name": "Sol Ring"}, {"oracle_id": SOL_RING, "name": "Sol Ring"}],
         "legalities": {"commander": "legal"}},
        {"oracle_id": PLAYTEST, "name": "Playtest Card", "layout": "normal", "type_line": "Sorcery",
         "color_identity": [], "legalities": {"commander": "not_legal", "vintage": "not_legal"}},
    ]


GERMAN_ELVES = "6a6a6a6a-6a6a-6a6a-6a6a-6a6a6a6a6a6a"
GERMAN_DELVER = "7a7a7a7a-7a7a-7a7a-7a7a-7a7a7a7a7a7a"


def all_printing_entries() -> list[dict]:
    """
    All printings in every language, as Scryfall's `all_cards` holds them: the default printings
    plus a German Llanowar Elves, a German Delver of Secrets (names on its faces) and a Japanese
    Sol Ring.
    """
    return printing_entries() + [
        {"id": GERMAN_ELVES, "oracle_id": LLANOWAR, "name": "Llanowar Elves", "printed_name": "Elfen von Llanowar",
         "layout": "normal", "set": "m19", "set_name": "Core Set 2019", "collector_number": "314", "lang": "de",
         "released_at": "2018-07-13", "games": ["paper"], "image_uris": {"normal": "https://img/m19-elves-de.jpg"}},
        {"id": GERMAN_DELVER, "oracle_id": DELVER, "name": "Delver of Secrets // Insectile Aberration",
         "layout": "transform", "set": "isd", "set_name": "Innistrad", "collector_number": "51", "lang": "de",
         "released_at": "2011-09-30", "games": ["paper"],
         "card_faces": [{"printed_name": "Geheimnissucher", "image_uris": {"normal": "https://img/isd-delver-de.jpg"}},
                        {"printed_name": "Insektenartige Monstrosität"}]},
        {"id": "1a1a1a1a-1a1a-1a1a-1a1a-1a1a1a1a1a1a", "oracle_id": SOL_RING, "name": "Sol Ring", "printed_name": "ソル・リング",
         "layout": "normal", "set": "c21", "set_name": "Commander 2021", "collector_number": "263", "lang": "ja",
         "released_at": "2021-04-23", "games": ["paper"], "image_uris": {"normal": "https://img/c21-ja.jpg"}},
    ]


def printing_entries() -> list[dict]:
    """
    Printings: two of Sol Ring, one each of Llanowar Elves and Delver of Secrets, a digital-only one
    of Llanowar Elves and one of the Arena card, one of an unknown card and the token.
    """
    return [
        {"id": "66666666-6666-6666-6666-666666666666", "oracle_id": LLANOWAR, "name": "Llanowar Elves",
         "layout": "normal", "set": "m19", "set_name": "Core Set 2019", "collector_number": "314", "lang": "en",
         "released_at": "2018-07-13", "games": ["paper"], "image_uris": {"normal": "https://img/m19-elves.jpg"},
         "prices": {"eur": "0.20", "eur_foil": "0.80", "usd": "0.25", "usd_foil": "1.00"}},
        {"id": "77777777-7777-7777-7777-777777777777", "oracle_id": DELVER, "name": "Delver of Secrets",
         "layout": "transform", "set": "isd", "set_name": "Innistrad", "collector_number": "51", "lang": "en",
         "released_at": "2011-09-30", "games": ["paper"],
         "card_faces": [{"oracle_id": DELVER, "image_uris": {"normal": "https://img/isd-delver.jpg"}}, {}]},
        {"id": "88888888-8888-8888-8888-888888888888", "oracle_id": ARENA_ONLY, "name": "A-Arena Card",
         "layout": "normal", "set": "ymid", "set_name": "Alchemy", "collector_number": "1", "lang": "en",
         "games": ["arena"]},
        {"id": "11111111-1111-1111-1111-111111111111", "oracle_id": SOL_RING, "name": "Sol Ring", "layout": "normal",
         "set": "c21", "set_name": "Commander 2021", "collector_number": "263", "lang": "en",
         "released_at": "2021-04-23", "games": ["paper", "mtgo"], "image_uris": {"normal": "https://img/c21.jpg"},
         "prices": {"eur": "1.50", "eur_foil": "3.00", "usd": "1.80", "usd_foil": None}},
        {"id": "22222222-2222-2222-2222-222222222222", "oracle_id": SOL_RING, "name": "Sol Ring", "layout": "normal",
         "set": "lea", "set_name": "Limited Edition Alpha", "collector_number": "270", "lang": "en",
         "released_at": "1993-08-05", "games": ["paper"], "image_uris": {"normal": "https://img/lea.jpg"},
         "prices": {"eur": "900.00", "eur_foil": None, "usd": "", "usd_foil": None}},
        {"id": "33333333-3333-3333-3333-333333333333", "oracle_id": LLANOWAR, "name": "Llanowar Elves",
         "layout": "normal", "set": "a25", "set_name": "Arena", "collector_number": "1", "lang": "en",
         "games": ["arena"]},
        {"id": "44444444-4444-4444-4444-444444444444", "oracle_id": "99999999-9999-9999-9999-999999999999",
         "name": "Unknown", "layout": "normal", "set": "xxx", "set_name": "X", "collector_number": "1", "lang": "en",
         "games": ["paper"]},
        {"id": "55555555-5555-5555-5555-555555555555", "oracle_id": TOKEN, "name": "Elf Warrior", "layout": "token",
         "set": "t", "set_name": "T", "collector_number": "1", "lang": "en", "games": ["paper"],
         "image_uris": {"normal": "https://img/elf-warrior-token.jpg"}},
    ]


class FakeScryfall:
    """
    An httpx transport responding like Scryfall: the bulk-data index, the two bulk files and
    searches from `searches` (query → oracle ids, paged by two). Records every request.
    """

    def __init__(self, searches: dict[str, list[str]] | None = None, failing: set[str] = frozenset(),
                 json_lines: bool = True, rate_limited: int = 0):
        self.searches = searches or {}
        self.rate_limited = rate_limited
        self.slept: list[float] = []
        self.json_lines = json_lines
        self.failing = failing
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = request.url
        if url.path == "/bulk-data":
            key, suffix = ("jsonl_download_uri", ".jsonl.gz") if self.json_lines else ("download_uri", ".json")
            return httpx.Response(200, json={"data": [
                {"type": "unique_artwork", key: f"https://data.scryfall.io/artwork{suffix}"},
                {"type": "oracle_cards", key: f"https://data.scryfall.io/oracle{suffix}"},
                {"type": "default_cards", key: f"https://data.scryfall.io/default{suffix}"},
                {"type": "all_cards", key: f"https://data.scryfall.io/all{suffix}"},
            ]})
        files = {"/oracle": oracle_entries, "/default": printing_entries, "/all": all_printing_entries}
        for prefix, entries in files.items():
            if url.path == f"{prefix}.json":
                return httpx.Response(200, content=json.dumps(entries()).encode())
            if url.path == f"{prefix}.jsonl.gz":
                lines = "\n".join(json.dumps(entry) for entry in entries()) + "\n"
                return httpx.Response(200, content=gzip.compress(lines.encode()))
        if url.path == "/cards/search":
            if self.rate_limited:
                self.rate_limited -= 1
                return httpx.Response(429, headers={"Retry-After": "7"}, json={"code": "rate_limited"})
            query = url.params["q"]
            if query in self.failing:
                return httpx.Response(500, json={"details": "boom"})
            ids = self.searches.get(query, [])
            if not ids:
                return httpx.Response(404, json={"details": "Your query didn’t match any cards."})
            page = int(url.params.get("page", "1"))
            chunk = ids[(page - 1) * 2:page * 2]
            more = page * 2 < len(ids)
            return httpx.Response(200, json={
                "data": [{"oracle_id": oracle_id} for oracle_id in chunk], "has_more": more,
                "next_page": f"https://api.scryfall.com/cards/search?q={query}&unique=cards&page={page + 1}" if more else None,
            })
        return httpx.Response(404)

    def client(self) -> Scryfall:
        return Scryfall(httpx.Client(transport=httpx.MockTransport(self.handler)), min_interval=0,
                        sleep=self.slept.append)
