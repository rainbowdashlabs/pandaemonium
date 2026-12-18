import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

FIND_MY_COMBOS = "https://backend.commanderspellbook.com/find-my-combos"
COMBO_PAGE = "https://commanderspellbook.com/combo/{id}/"
HEADERS = {"User-Agent": "Pandaemonium/1.0", "Accept": "application/json"}
CACHE_SECONDS = 24 * 3600
FAILURE_SECONDS = 60
TIMEOUT_SECONDS = 10
ALMOST_LIMIT = 20
CACHE_ENTRIES = 500


class ComboError(Exception):
    """Commander Spellbook could not be asked or gave an answer that could not be read."""


@dataclass(frozen=True)
class ComboCard:
    """A card a combo uses: its oracle id where Commander Spellbook knows it, and its name."""

    oracle_id: str | None
    name: str


@dataclass(frozen=True)
class Combo:
    """
    A combo from Commander Spellbook: the cards it uses, what it achieves, how it goes, where to
    read about it, and the cards the deck lacks for it (none for a combo the deck holds).
    """

    id: str
    cards: list[ComboCard]
    results: list[str]
    description: str
    link: str
    missing: list[ComboCard]


@dataclass(frozen=True)
class ComboReport:
    """The combos a deck holds, and those it lacks one card for, in the deck's colours."""

    included: list[Combo]
    almost: list[Combo]


def _combo(variant: dict, deck_ids: set[str], deck_names: set[str]) -> Combo:
    cards = [ComboCard(use["card"].get("oracleId"), use["card"]["name"]) for use in variant.get("uses", [])]
    return Combo(
        id=str(variant["id"]), cards=cards,
        results=[produce["feature"]["name"] for produce in variant.get("produces", [])],
        description=variant.get("description") or "",
        link=COMBO_PAGE.format(id=variant["id"]),
        missing=[card for card in cards
                 if (card.oracle_id not in deck_ids if card.oracle_id else card.name not in deck_names)],
    )


class ComboFinder:
    """
    Asks Commander Spellbook's `find-my-combos` which combos a deck holds and which it lacks one
    card for. Only card names leave the app. Requests go out `min_interval` seconds apart (a slot is
    reserved under the lock, the request itself runs outside it, with TIMEOUT_SECONDS), an answer
    is kept for CACHE_SECONDS per list of cards and a failure for FAILURE_SECONDS, so opening the
    same deck again asks nothing and a Commander Spellbook outage does not hold up every deck view.
    Combos that need other colours or another commander are left out.
    """

    def __init__(self, client: httpx.Client, min_interval: float = 1.0, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self._client = client
        self._min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._last = -min_interval
        self._cache: dict[tuple, tuple[float, ComboReport | None]] = {}
        self._lock = threading.Lock()

    def find(self, commanders: list[ComboCard], main: list[ComboCard]) -> ComboReport:
        """The combos of a deck with these commanders and main deck cards; raises ComboError when Commander Spellbook cannot answer."""
        key = (tuple(sorted(card.name for card in commanders)), tuple(sorted(card.name for card in main)))
        with self._lock:
            now = self._clock()
            cached = self._cache.get(key)
            if cached is not None:
                kept_at, report = cached
                if report is not None and now - kept_at < CACHE_SECONDS:
                    return report
                if report is None and now - kept_at < FAILURE_SECONDS:
                    raise ComboError("Commander Spellbook failed moments ago")
            slot = max(now, self._last + self._min_interval)
            self._last = slot
        wait = slot - self._clock()
        if wait > 0:
            self._sleep(wait)
        try:
            report = self._ask(commanders, main)
        except ComboError:
            self._keep(key, None)
            raise
        self._keep(key, report)
        return report

    def _keep(self, key: tuple, report: ComboReport | None) -> None:
        """Stores an answer (None for a failure), dropping the oldest once CACHE_ENTRIES are held."""
        with self._lock:
            self._cache.pop(key, None)
            self._cache[key] = (self._clock(), report)
            while len(self._cache) > CACHE_ENTRIES:
                self._cache.pop(next(iter(self._cache)))

    def _ask(self, commanders: list[ComboCard], main: list[ComboCard]) -> ComboReport:
        body = {"commanders": [{"card": card.name, "quantity": 1} for card in commanders],
                "main": [{"card": card.name, "quantity": 1} for card in main]}
        try:
            response = self._client.post(FIND_MY_COMBOS, json=body, headers=HEADERS, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            results = response.json()["results"]
            deck_ids = {card.oracle_id for card in [*commanders, *main] if card.oracle_id}
            deck_names = {card.name for card in [*commanders, *main]}
            included = [_combo(variant, deck_ids, deck_names) for variant in results.get("included", [])]
            almost = sorted(results.get("almostIncluded", []), key=lambda variant: -(variant.get("popularity") or 0))
            return ComboReport(included=included, almost=[_combo(variant, deck_ids, deck_names) for variant in almost[:ALMOST_LIMIT]])
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            logger.warning("Commander Spellbook could not be asked: %s", error)
            raise ComboError(str(error)) from error
