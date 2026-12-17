import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable


class LoginThrottle:
    """
    Limits password attempts per client address and per username within a sliding window. An
    attempt is counted before the password is checked (`attempt`), in the same lock as the check
    against the limit, so parallel requests cannot all slip through before the first failure is
    recorded; a successful attempt is taken back (`succeeded`). Held in memory: a restart forgets,
    which is acceptable for one instance. Callers pass normalised usernames.
    """

    def __init__(self, per_address: int, per_username: int, window_seconds: float,
                 clock: Callable[[], float] = time.monotonic):
        self._limits = {"address": per_address, "username": per_username}
        self._window = window_seconds
        self._clock = clock
        self._attempts: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def attempt(self, address: str, username: str) -> int:
        """
        Counts an attempt for both keys and returns 0, or, if either key is at its limit, counts
        nothing and returns the seconds until an attempt is allowed again.
        """
        keys = (("address", address), ("username", username))
        with self._lock:
            now = self._clock()
            wait = max(self._wait(key, now) for key in keys)
            if wait:
                return wait
            for key in keys:
                self._attempts[key].append(now)
            return 0

    def succeeded(self, address: str, username: str) -> None:
        """Takes back the attempt of a successful sign-in and clears the username's earlier failures."""
        with self._lock:
            self._attempts.pop(("username", username), None)
            attempts = self._attempts.get(("address", address))
            if attempts:
                attempts.pop()
                if not attempts:
                    del self._attempts[("address", address)]

    def _wait(self, key: tuple[str, str], now: float) -> int:
        self._prune(key, now)
        attempts = self._attempts.get(key)
        if not attempts or len(attempts) < self._limits[key[0]]:
            return 0
        return max(1, int(attempts[0] + self._window - now) + 1)

    def _prune(self, key: tuple[str, str], now: float) -> None:
        attempts = self._attempts.get(key)
        if attempts is None:
            return
        while attempts and attempts[0] <= now - self._window:
            attempts.popleft()
        if not attempts:
            del self._attempts[key]
