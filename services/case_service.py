"""
services/case_service.py — Loads every firm's cases and keeps one cached snapshot.

* All firms load in parallel; one firm failing never blocks the others
  (fail soft — the dashboard shows which firm is missing and why).
* The snapshot is reused for CACHE_TTL_SECONDS. After that it is refreshed in
  the background while the old one keeps being served, so a filter click
  never waits for GHL. "Refresh" forces a reload. One GHL read at a time.
* After loading, category values are canonicalised across firms so
  "JOSHUA RASCO" and "Joshua Rasco" count as one case manager.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional

from models.case import Case, CaseSnapshot
from models.column import ColumnCatalog
from models.firm import FirmRegistry
from services.case_source import CaseSource

log = logging.getLogger(__name__)


class CategoryCanonicalizer:
    """Collapse case/spacing variants of the same category value to one spelling."""

    def __init__(self, catalog: ColumnCatalog):
        self._keys = [c.key for c in catalog.columns if c.type == "category"]

    def apply(self, cases: Iterable[Case]) -> None:
        cases = list(cases)
        for key in self._keys:
            variants: dict[str, Counter] = defaultdict(Counter)
            for case in cases:
                value = case.values.get(key)
                if isinstance(value, str):
                    variants[value.casefold()][value] += 1
            canonical = {fold: self._pick(counter) for fold, counter in variants.items() if len(counter) > 1}
            if not canonical:
                continue
            for case in cases:
                value = case.values.get(key)
                if isinstance(value, str):
                    case.values[key] = canonical.get(value.casefold(), value)

    @staticmethod
    def _pick(counter: Counter) -> str:
        # Most common spelling wins; ties prefer mixed case over ALL CAPS.
        return max(counter.items(), key=lambda kv: (kv[1], not kv[0].isupper(), kv[0]))[0]


class CaseService:
    """Holds one snapshot of every firm's cases.

    Stale-while-revalidate: once a snapshot exists, requests NEVER wait for GHL.
    When it is older than the TTL, the old snapshot is still served while one
    background thread re-reads GHL; the new snapshot replaces it when done.
    Only the very first load (nothing to show yet) and an explicit Refresh wait.
    """

    def __init__(
        self,
        source: CaseSource,
        firms: FirmRegistry,
        canonicalizer: CategoryCanonicalizer,
        ttl_seconds: int = 900,
        clock: Callable[[], float] = time.monotonic,
        run_in_background: Optional[Callable[[Callable[[], None]], None]] = None,
    ):
        self._source = source
        self._firms = firms
        self._canonicalizer = canonicalizer
        self._ttl = ttl_seconds
        self._clock = clock
        self._run_in_background = run_in_background or _start_daemon_thread
        self._snapshot: Optional[CaseSnapshot] = None
        self._loaded_at_mono = 0.0
        self._load_lock = threading.Lock()     # at most one GHL read at a time

    def snapshot(self, force_refresh: bool = False) -> CaseSnapshot:
        current = self._snapshot
        if current is None or force_refresh:
            return self._load_now(force_refresh)
        if self.is_stale:
            self._refresh_in_background()
        return current

    def cached_snapshot(self) -> Optional[CaseSnapshot]:
        return self._snapshot

    @property
    def is_refreshing(self) -> bool:
        return self._load_lock.locked()

    @property
    def is_stale(self) -> bool:
        return self._snapshot is None or (self._clock() - self._loaded_at_mono) >= self._ttl

    # ── Loading ─────────────────────────────────────────────────────────────
    def _load_now(self, force_refresh: bool) -> CaseSnapshot:
        loaded_before = self._loaded_at_mono
        with self._load_lock:
            # Someone else finished a load while we waited: use it instead of reading GHL again.
            if self._snapshot is not None and self._loaded_at_mono != loaded_before:
                return self._snapshot
            if self._snapshot is not None and not force_refresh and not self.is_stale:
                return self._snapshot
            self._store(self._load())
            return self._snapshot  # type: ignore[return-value]

    def _refresh_in_background(self) -> None:
        if not self._load_lock.acquire(blocking=False):
            return  # a refresh is already running

        def work() -> None:
            try:
                self._store(self._load())
            except Exception:  # noqa: BLE001 — keep serving the old snapshot
                log.exception("Background refresh from GHL failed; keeping the previous data")
            finally:
                self._load_lock.release()

        try:
            self._run_in_background(work)
        except Exception:
            self._load_lock.release()
            raise

    def _store(self, snapshot: CaseSnapshot) -> None:
        self._snapshot = snapshot
        self._loaded_at_mono = self._clock()

    def _load(self) -> CaseSnapshot:
        firms = self._firms.all
        with ThreadPoolExecutor(max_workers=max(1, len(firms))) as pool:
            results = list(pool.map(self._source.load_firm, firms))
        cases = [case for result in results for case in result.cases]
        self._canonicalizer.apply(cases)
        return CaseSnapshot(
            cases=tuple(cases),
            loaded_at=datetime.now(timezone.utc),
            firm_status={r.status.firm_key: r.status for r in results},
        )


def _start_daemon_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="ghl-refresh", daemon=True).start()
