"""In-memory TTL + LRU cache for read calls.

Key: ``(method, repr(args), repr(sorted(kwargs)))``. Values are deep-copied on
the way out so callers can mutate results freely. Thread-safe.

* ``GARMIN_EVERYTHING_CACHE_TTL`` seconds (default 300, ``0`` disables)
* at most ``maxsize`` entries (default 512), least recently used evicted first
* any write call clears the whole cache (see ``GarminSession.call``)
* ``fresh=True`` on ``garmin_call`` / the hand-written tools bypasses a hit and
  refreshes the entry
"""

from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

DEFAULT_TTL = 300.0
DEFAULT_MAXSIZE = 512

_MISS = object()


def make_key(method: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[str, str, str]:
    return (method, repr(args), repr(sorted(kwargs.items())))


class TTLCache:
    def __init__(self, ttl: float = DEFAULT_TTL, maxsize: int = DEFAULT_MAXSIZE,
                 clock: Callable[[], float] = time.monotonic):
        self.ttl = float(ttl)
        self.maxsize = int(maxsize)
        self._clock = clock
        self._lock = threading.Lock()
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    @property
    def enabled(self) -> bool:
        return self.ttl > 0 and self.maxsize > 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def get(self, key: Any) -> Any:
        """Return a deep copy of the cached value, or the ``MISS`` sentinel."""
        if not self.enabled:
            return _MISS
        with self._lock:
            item = self._data.get(key)
            if item is None:
                self.misses += 1
                return _MISS
            expires, value = item
            if expires <= self._clock():
                del self._data[key]
                self.misses += 1
                return _MISS
            self._data.move_to_end(key)
            self.hits += 1
            return copy.deepcopy(value)

    def set(self, key: Any, value: Any) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._data[key] = (self._clock() + self.ttl, copy.deepcopy(value))
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"enabled": self.enabled, "ttl_s": self.ttl, "maxsize": self.maxsize,
                    "entries": len(self._data), "hits": self.hits, "misses": self.misses}


MISS = _MISS
