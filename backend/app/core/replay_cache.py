"""In-memory replay of AI answers, keyed by the client's Idempotency-Key.

In-memory only, on purpose: this cache must never be written to disk. A restart forgets the answers,
and a retry after a restart simply runs the model again. An expired answer can no longer be read, but it
leaves memory only at the next ``get`` or ``put``.
"""

import copy
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

REPLAY_TTL_SECONDS = 600
REPLAY_MAX_ENTRIES = 32


class ReplayMismatchError(ValueError):
    """The key is stored, but for a request with a different fingerprint."""


@dataclass(frozen=True)
class _Entry:
    fingerprint: str
    stored_at: float
    data: dict[str, Any]


class ReplayCache:
    """Maps a key to the answer stored for it, for a limited time and number of entries.

    ``get`` returns a copy of the stored answer; ``put`` stores a copy of the given answer. Callers
    therefore cannot change what is stored.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        ttl_seconds: float = REPLAY_TTL_SECONDS,
        max_entries: int = REPLAY_MAX_ENTRIES,
    ) -> None:
        self._clock = clock
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._entries: OrderedDict[str, _Entry] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str, fingerprint: str) -> dict[str, Any] | None:
        """Return the stored answer, None when unknown or expired; raise when the fingerprint differs."""
        with self._lock:
            self._drop_expired()
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.fingerprint != fingerprint:
                raise ReplayMismatchError("Idempotency key was stored for a different request.")
            return copy.deepcopy(entry.data)

    def put(self, key: str, fingerprint: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._drop_expired()
            self._entries.pop(key, None)
            self._entries[key] = _Entry(fingerprint, self._clock(), copy.deepcopy(data))
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def _drop_expired(self) -> None:
        now = self._clock()
        expired = [key for key, entry in self._entries.items() if now - entry.stored_at >= self._ttl_seconds]
        for key in expired:
            del self._entries[key]
