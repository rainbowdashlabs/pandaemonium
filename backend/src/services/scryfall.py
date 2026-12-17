import logging
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

API = "https://api.scryfall.com"
HEADERS = {"User-Agent": "Pandaemonium/1.0", "Accept": "application/json"}


def _retry_after(response: httpx.Response) -> float:
    """The wait after a 429: the time its `Retry-After` header sets, else a minute."""
    try:
        return max(1.0, float(response.headers.get("retry-after", "60")))
    except ValueError:
        return 60.0


class ScryfallError(RuntimeError):
    """Scryfall returned an error or something unexpected."""


class Scryfall:
    """
    The few Scryfall endpoints the card data jobs use. Requests to the API keep at least
    `min_interval` seconds apart, one a second by default: Scryfall allows searches only twice a
    second and still throttles a long run at that pace; after a 429
    the client waits for the time its `Retry-After` header sets (else a minute) and tries again,
    at most `max_retries` times. Bulk files come from the download host, which has no such limit.
    """

    def __init__(self, client: httpx.Client, min_interval: float = 1.0, max_retries: int = 3,
                 sleep=time.sleep):
        self._client = client
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._sleep = sleep
        self._last = 0.0
        self._lock = threading.Lock()

    def _get(self, url: str, params: dict | None = None) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            with self._lock:
                wait = self._last + self._min_interval - time.monotonic()
                if wait > 0:
                    self._sleep(wait)
                response = self._client.get(url, params=params, headers=HEADERS)
                self._last = time.monotonic()
                if response.status_code != 429 or attempt == self._max_retries:
                    return response
                delay = _retry_after(response)
                logger.warning("Scryfall rate-limited a request, waiting %s s", delay)
                self._sleep(delay)
        return response

    def bulk_download_uri(self, kind: str) -> str:
        """
        The download address of the bulk file `kind`, such as `oracle_cards` or `default_cards`:
        gzipped JSON lines where Scryfall offers them, else the older JSON array.
        """
        response = self._get(f"{API}/bulk-data")
        response.raise_for_status()
        for entry in response.json().get("data", []):
            if entry.get("type") == kind:
                uri = entry.get("jsonl_download_uri") or entry.get("download_uri")
                if uri:
                    return uri
        raise ScryfallError(f"Scryfall offers no bulk file {kind!r}")

    def download(self, url: str, target: Path) -> Path:
        """Streams a file to `target` through a temporary file, so an aborted download leaves no half file."""
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(target.suffix + ".part")
        with self._client.stream("GET", url, headers=HEADERS, timeout=httpx.Timeout(30, read=300)) as response:
            response.raise_for_status()
            with partial.open("wb") as file:
                for chunk in response.iter_bytes(1 << 20):
                    file.write(chunk)
        partial.replace(target)
        return target

    def search_oracle_ids(self, query: str) -> Iterator[str]:
        """The oracle ids of every card the search finds, page by page; nothing for a search without results."""
        params: dict | None = {"q": query, "unique": "cards"}
        url = f"{API}/cards/search"
        while url:
            response = self._get(url, params)
            if response.status_code == 404:
                return
            if response.status_code != 200:
                raise ScryfallError(f"Search {query!r} failed with {response.status_code}: {response.text[:200]}")
            page = response.json()
            for card in page.get("data", []):
                oracle_id = card.get("oracle_id") or (card.get("card_faces") or [{}])[0].get("oracle_id")
                if oracle_id:
                    yield oracle_id
            url = page.get("next_page") if page.get("has_more") else None
            params = None
