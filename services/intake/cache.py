"""
services/intake/cache.py — In-memory report cache for the New Leads and
Pipeline & Stage tabs.

  * A report is built at most once per TTL per server instance; one lock per
    key means two people opening a tab at once trigger a single GHL pull.
  * Stale-while-revalidate (same idea as Cases Overview): once a report exists,
    an expired copy is still served instantly while ONE background thread
    rebuilds it — nobody waits a minute because the 15 minutes ran out.
    Only the very first load and a forced refresh wait.
  * A forced refresh is ignored if the copy is younger than min_refresh_seconds,
    so the Refresh button can't flood GHL's rate limit (shared with n8n).
  * A failed background rebuild keeps the old copy.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Generic, Optional, Tuple, TypeVar

log = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass(frozen=True)
class CacheEntry(Generic[T]):
    value: T
    fetched_at: datetime           # UTC
    refreshing: bool = False       # True when served stale while a rebuild runs


def _start_daemon_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="intake-refresh", daemon=True).start()


class TTLCache:
    def __init__(self, ttl_seconds: int, min_refresh_seconds: int = 60,
                 clock: Callable[[], float] = time.monotonic,
                 run_in_background: Callable[[Callable[[], None]], None] = _start_daemon_thread):
        self._ttl = max(0, ttl_seconds)
        self._min_refresh = max(0, min_refresh_seconds)
        self._clock = clock
        self._run_in_background = run_in_background
        self._entries: Dict[str, Tuple[float, CacheEntry]] = {}
        self._locks: Dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def peek(self, key: str) -> Optional[CacheEntry]:
        cached = self._entries.get(key)
        return cached[1] if cached else None

    def get_or_compute(self, key: str, factory: Callable[[], Any], *, force: bool = False,
                       background: Optional[Callable[[], Any]] = None) -> CacheEntry:
        """
        factory:    builds the value (called while the caller waits).
        background: if given, an expired value is served at once and this builds
                    the replacement on a background thread (stale-while-revalidate).
                    Without it, an expired value is rebuilt while the caller waits.
        """
        lock = self._lock_for(key)
        cached = self._entries.get(key)
        if cached and not force and background is not None:
            created, entry = cached
            if self._clock() - created >= self._ttl:
                started = self._refresh_in_background(key, lock, background)
                return CacheEntry(entry.value, entry.fetched_at, refreshing=started or lock.locked())
            return entry

        with lock:
            now = self._clock()
            cached = self._entries.get(key)
            if cached:
                created, entry = cached
                age = now - created
                if age < self._ttl and not force:
                    return entry
                if force and age < self._min_refresh:
                    return entry
            return self._store(key, factory())

    def _store(self, key: str, value: Any) -> CacheEntry:
        entry = CacheEntry(value, datetime.now(timezone.utc))
        self._entries[key] = (self._clock(), entry)
        return entry

    def _refresh_in_background(self, key: str, lock: threading.Lock, build: Callable[[], Any]) -> bool:
        if not lock.acquire(blocking=False):
            return False                      # a rebuild (or a waiting load) is already running

        def work() -> None:
            try:
                self._store(key, build())
            except Exception:  # noqa: BLE001 — keep serving the previous copy
                log.exception("Background rebuild of %s failed; keeping the previous copy", key)
            finally:
                lock.release()

        try:
            self._run_in_background(work)
        except Exception:
            lock.release()
            raise
        return True
