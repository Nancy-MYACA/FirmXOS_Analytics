"""
models/clio/client.py — Read-only access to the Clio API (v4) for accounts with no GHL.

Security rules this file enforces:
  * Read-only: the client has GET methods only. There is no way to send POST,
    PATCH or DELETE to Clio from this app.
  * The token-broker link (CLIO_LEGACY_ZENTORY / CLIO_LEGACY_DTL) is the real secret: anyone with
    it can get a Clio token. It is never logged, never put in an error message,
    and never sent to the browser. Errors from `requests` include the full URL,
    so they are caught and replaced with a plain message (`from None` also
    drops them from tracebacks).
  * The access token is held in memory only and is sent only to Clio's own API
    host. Clio's "next page" links are followed only if they point to that host.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Mapping, Optional
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})
_BACKOFF_SECONDS = (2, 5, 10, 20, 30)


class ClioApiError(RuntimeError):
    def __init__(self, status: Optional[int], message: str):
        super().__init__(message)
        self.status = status


class ClioTokenProvider:
    """Gets a short-lived Clio access token from the token broker and reuses it for a while."""

    def __init__(self, broker_url: str, timeout_seconds: int = 20, reuse_seconds: int = 600):
        if not broker_url:
            raise ValueError("A Clio token-broker link is required")
        self._broker_url = broker_url
        self._timeout = timeout_seconds
        self._reuse = reuse_seconds
        self._token: Optional[str] = None
        self._fetched_at = 0.0
        self._lock = threading.Lock()

    def __repr__(self) -> str:  # never print the link
        return "ClioTokenProvider(<hidden>)"

    def token(self, force_new: bool = False) -> str:
        with self._lock:
            if self._token and not force_new and time.monotonic() - self._fetched_at < self._reuse:
                return self._token
            self._token = self._fetch()
            self._fetched_at = time.monotonic()
            return self._token

    def _fetch(self) -> str:
        try:
            resp = requests.get(self._broker_url, timeout=self._timeout)
        except requests.RequestException:
            raise ClioApiError(None, "Could not reach the Clio token broker.") from None
        if resp.status_code != 200:
            raise ClioApiError(resp.status_code, f"The Clio token broker answered {resp.status_code}.")
        try:
            body = resp.json()
        except ValueError:
            raise ClioApiError(200, "The Clio token broker did not return JSON.") from None
        token = body.get("access_token") if isinstance(body, dict) else None
        if not token or body.get("success") is False:
            raise ClioApiError(200, "The Clio token broker did not return a token.")
        return str(token)


class ReadOnlyClioClient:
    """GET-only wrapper around the Clio v4 API."""

    def __init__(self, tokens: ClioTokenProvider, base_url: str = "https://app.clio.com/api/v4",
                 timeout_seconds: int = 60, max_retry_seconds: int = 120):
        self._tokens = tokens
        self._base_url = base_url.rstrip("/")
        self._host = urlparse(self._base_url).hostname
        self._timeout = timeout_seconds
        self._max_retry_seconds = max_retry_seconds
        self._session = requests.Session()

    def __repr__(self) -> str:
        return f"ReadOnlyClioClient(host={self._host!r})"

    def get(self, path: str, params: Optional[Mapping[str, Any]] = None) -> dict:
        if not path.startswith("/"):
            raise ValueError("Clio paths must start with '/'")
        return self._get(f"{self._base_url}{path}", params, label=path)

    def get_next(self, next_url: str) -> dict:
        """Follow a paging link Clio returned — only if it points at Clio's own API host."""
        parsed = urlparse(next_url)
        if parsed.scheme != "https" or parsed.hostname != self._host:
            raise ClioApiError(None, "Refused a paging link that does not point to Clio.")
        return self._get(next_url, None, label=parsed.path)

    def _get(self, url: str, params: Optional[Mapping[str, Any]], label: str) -> dict:
        deadline = time.monotonic() + self._max_retry_seconds
        attempt, refreshed = 0, False
        token = self._tokens.token()
        while True:
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            try:
                resp = self._session.get(url, headers=headers, params=params, timeout=self._timeout)
            except requests.RequestException:
                if time.monotonic() >= deadline:
                    raise ClioApiError(None, f"Could not reach Clio ({label}).") from None
                self._sleep(attempt, None)
                attempt += 1
                continue

            if resp.status_code == 200:
                try:
                    return resp.json()
                except ValueError:
                    if time.monotonic() >= deadline:
                        raise ClioApiError(200, f"Clio response was cut off ({label}).") from None
                    self._sleep(attempt, None)
                    attempt += 1
                    continue

            if resp.status_code == 401 and not refreshed:   # token expired: get a fresh one once
                token = self._tokens.token(force_new=True)
                refreshed = True
                continue

            if resp.status_code in RETRYABLE_STATUS and time.monotonic() < deadline:
                log.warning("Clio GET %s -> %s, retrying", label, resp.status_code)
                self._sleep(attempt, resp.headers.get("Retry-After"))
                attempt += 1
                continue

            raise ClioApiError(resp.status_code, f"Clio answered {resp.status_code} for {label}.")

    @staticmethod
    def _sleep(attempt: int, retry_after: Optional[str]) -> None:
        wait = _BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)]
        if retry_after:
            try:
                wait = max(wait, float(retry_after))
            except ValueError:
                pass
        time.sleep(wait)
