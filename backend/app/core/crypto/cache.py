"""Process-local cache of UNWRAPPED data keys.

Bounded (LRU, `ALLY_DEK_CACHE_MAX`) and time-limited (`ALLY_DEK_CACHE_TTL_SECONDS`,
default 300 s) so a key provider is called at most about once per founder and
domain per TTL, while a destroyed or rotated key stops being served from memory
within one TTL in every OTHER process. The process that destroys a key evicts
it immediately.

Plaintext keys live only here. Nothing in this module logs, serialises or
returns them except to CryptoService.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable


class DataKeyCache:
    def __init__(self, *, ttl_seconds: float = 300.0, max_entries: int = 2048,
                 clock: Callable[[], float] = time.monotonic):
        self._ttl = max(0.0, float(ttl_seconds))
        self._max = max(1, int(max_entries))
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: OrderedDict[tuple[int, str, int], tuple[float, bytes]] = OrderedDict()
        self._active: dict[tuple[int, str], tuple[float, int]] = {}

    def __repr__(self) -> str:  # never show keys
        return f"DataKeyCache(entries={len(self._keys)})"

    # --- keys by version ---------------------------------------------------

    def get(self, founder_id: int, domain: str, version: int) -> bytes | None:
        key = (founder_id, domain, version)
        with self._lock:
            hit = self._keys.get(key)
            if hit is None:
                return None
            expires, dek = hit
            if self._clock() >= expires:
                del self._keys[key]
                return None
            self._keys.move_to_end(key)
            return dek

    def put(self, founder_id: int, domain: str, version: int, dek: bytes) -> None:
        if self._ttl <= 0:
            return
        key = (founder_id, domain, version)
        with self._lock:
            self._keys[key] = (self._clock() + self._ttl, dek)
            self._keys.move_to_end(key)
            while len(self._keys) > self._max:
                self._keys.popitem(last=False)

    # --- which version is active ------------------------------------------

    def get_active_version(self, founder_id: int, domain: str) -> int | None:
        with self._lock:
            hit = self._active.get((founder_id, domain))
            if hit is None:
                return None
            expires, version = hit
            if self._clock() >= expires:
                del self._active[(founder_id, domain)]
                return None
            return version

    def put_active_version(self, founder_id: int, domain: str, version: int) -> None:
        if self._ttl <= 0:
            return
        with self._lock:
            self._active[(founder_id, domain)] = (self._clock() + self._ttl, version)
            if len(self._active) > self._max:
                self._active.pop(next(iter(self._active)))

    # --- eviction ------------------------------------------------------------

    def evict_founder(self, founder_id: int, domain: str | None = None) -> None:
        with self._lock:
            for version_key in [k for k in self._keys if k[0] == founder_id
                                and (domain is None or k[1] == domain)]:
                del self._keys[version_key]
            for active_key in [k for k in self._active if k[0] == founder_id
                               and (domain is None or k[1] == domain)]:
                del self._active[active_key]

    def clear(self) -> None:
        with self._lock:
            self._keys.clear()
            self._active.clear()
