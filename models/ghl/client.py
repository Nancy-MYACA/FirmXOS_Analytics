"""
models/ghl/client.py — Read-only HTTP client for the GHL (LeadConnector) v2 API.

This dashboard must never change anything in GHL. The guarantee is
structural, not a convention:
  * the only public methods are get() and search();
  * search() is a POST, so it is restricted to an allow-list of GHL search
    endpoints that only read data (/contacts/search);
  * any other method/path raises ReadOnlyViolation before a request is made.

Retries: 429 (rate limit) and 5xx are retried with growing waits (honouring
Retry-After) until GHL_MAX_RETRY_SECONDS is spent. 4xx errors other than 429
are returned immediately as GhlApiError — waiting will not fix a bad key.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Mapping, Optional

import requests

log = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})
_BACKOFF_SECONDS = (2, 4, 8, 15, 30)


class ReadOnlyViolation(RuntimeError):
    """Raised if code ever tries to send a writing request to GHL."""


class GhlApiError(RuntimeError):
    def __init__(self, status: Optional[int], message: str):
        super().__init__(f"GHL API error {status}: {message}" if status else f"GHL request failed: {message}")
        self.status = status


class ReadOnlyGhlClient:
    """Thin, read-only wrapper around requests for one GHL API key."""

    # POST endpoints that only *read* data. Nothing else may be POSTed.
    READ_ONLY_POST_PATHS = frozenset({"/contacts/search"})

    def __init__(
        self,
        api_key: str,
        base_url: str,
        api_version: str,
        timeout_seconds: int = 60,
        max_retry_seconds: int = 90,
    ):
        if not api_key:
            raise ValueError("A GHL API key is required")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._api_version = api_version
        self._timeout = timeout_seconds
        self._max_retry_seconds = max_retry_seconds
        self._local = threading.local()   # one requests.Session per worker thread

    def __repr__(self) -> str:  # never print the key
        return f"ReadOnlyGhlClient(base_url={self._base_url!r})"

    # ── Public, read-only surface ───────────────────────────────────────────
    def get(self, path: str, params: Optional[Mapping[str, Any]] = None) -> dict:
        return self._request("GET", path, params=params)

    def search(self, path: str, body: Mapping[str, Any]) -> dict:
        return self._request("POST", path, json=body)

    # ── Internals ───────────────────────────────────────────────────────────
    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            session.headers.update(
                {
                    "Authorization": f"Bearer {self._api_key}",
                    "Version": self._api_version,
                    "Accept": "application/json",
                }
            )
            self._local.session = session
        return session

    @classmethod
    def assert_read_only(cls, method: str, path: str) -> None:
        method = method.upper()
        if method == "GET":
            return
        if method == "POST" and path in cls.READ_ONLY_POST_PATHS:
            return
        raise ReadOnlyViolation(f"Blocked {method} {path}: this dashboard is read-only for GHL")

    def _request(self, method: str, path: str, **kwargs) -> dict:
        if not path.startswith("/"):
            raise ValueError("GHL paths must start with '/'")
        self.assert_read_only(method, path)

        url = f"{self._base_url}{path}"
        deadline = time.monotonic() + self._max_retry_seconds
        attempt = 0
        while True:
            try:
                resp = self._session().request(method, url, timeout=self._timeout, **kwargs)
            except requests.RequestException as exc:
                if time.monotonic() >= deadline:
                    raise GhlApiError(None, f"{method} {path}: {exc.__class__.__name__}") from exc
                self._sleep(attempt, None)
                attempt += 1
                continue

            if resp.status_code < 400:
                try:
                    return resp.json()
                except ValueError as exc:
                    # A 200 whose body isn't valid JSON is almost always a large page cut off
                    # mid-download (DTL pages are several MB). That's transient: retry it.
                    log.warning("GHL %s %s -> 200 but body unreadable (%s bytes), retrying",
                                method, path, len(resp.content))
                    if time.monotonic() >= deadline:
                        raise GhlApiError(None, f"{path}: response was cut off (incomplete JSON)") from exc
                    self._sleep(attempt, None)
                    attempt += 1
                    continue

            if resp.status_code in RETRYABLE_STATUS and time.monotonic() < deadline:
                log.warning("GHL %s %s -> %s, retrying", method, path, resp.status_code)
                self._sleep(attempt, resp.headers.get("Retry-After"))
                attempt += 1
                continue

            raise GhlApiError(resp.status_code, f"{path}: {resp.text[:300]}")

    @staticmethod
    def _sleep(attempt: int, retry_after: Optional[str]) -> None:
        wait = _BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)]
        if retry_after:
            try:
                wait = max(wait, float(retry_after))
            except ValueError:
                pass
        time.sleep(wait)
