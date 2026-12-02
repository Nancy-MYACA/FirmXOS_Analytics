"""
services/case_source.py — Where cases come from.

CaseSource is the abstraction CaseService depends on (dependency
inversion). GhlCaseSource is the production implementation: it reads one
firm's metadata + case contacts from GHL and maps them to Cases. Tests use
an in-memory source with the same interface.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, Protocol

from models.case import Case, FirmLoadStatus
from models.firm import Firm
from models.ghl.client import GhlApiError
from models.ghl.repository import GhlLocationRepository
from services.case_mapper import CaseMapper
from services.firm_context import FirmContextBuilder

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FirmLoadResult:
    cases: list[Case]
    status: FirmLoadStatus


class CaseSource(Protocol):
    def load_firm(self, firm: Firm) -> FirmLoadResult: ...


RepositoryFactory = Callable[[Firm], GhlLocationRepository]


class GhlCaseSource:
    def __init__(self, repository_factory: RepositoryFactory, context_builder: FirmContextBuilder, mapper: CaseMapper):
        self._repository_factory = repository_factory
        self._context_builder = context_builder
        self._mapper = mapper

    def load_firm(self, firm: Firm) -> FirmLoadResult:
        started = time.monotonic()
        if not firm.is_configured:
            return FirmLoadResult([], FirmLoadStatus(
                firm.key, firm.label, ok=False, configured=False,
                error=f"Not configured — set GHL_{firm.env_prefix}_API_KEY and GHL_{firm.env_prefix}_LOCATION_ID",
            ))
        try:
            repo = self._repository_factory(firm)
            ctx = self._context_builder.build(firm, repo.custom_fields(), repo.users(), repo.pipelines())
            fetched = repo.contacts_with_tag(firm.case_tag)
            cases = [self._mapper.map(contact, ctx) for contact in fetched.contacts]
        except GhlApiError as exc:
            log.error("Loading %s failed: %s", firm.label, exc)
            return self._failed(firm, started, _friendly_error(exc))
        except Exception:  # noqa: BLE001 — one firm's bad data must not take down the others
            log.exception("Unexpected error loading %s", firm.label)
            return self._failed(firm, started, "Unexpected error while reading this firm (see server log).")

        return FirmLoadResult(cases, FirmLoadStatus(
            firm.key, firm.label, ok=True, configured=True,
            case_count=len(cases), seconds=time.monotonic() - started,
            complete=fetched.complete, missing_columns=ctx.missing_columns,
        ))

    @staticmethod
    def _failed(firm: Firm, started: float, message: str) -> FirmLoadResult:
        return FirmLoadResult([], FirmLoadStatus(
            firm.key, firm.label, ok=False, configured=True,
            seconds=time.monotonic() - started, error=message,
        ))


def _friendly_error(exc: GhlApiError) -> str:
    if exc.status in (401, 403):
        return "GHL rejected the API key (check it in the environment settings)."
    if exc.status == 429:
        return "GHL rate limit reached — try Refresh in a minute."
    if exc.status is None and "cut off" in str(exc):
        return "GHL's response kept getting cut off mid-download (slow or unstable connection). Press Refresh."
    if exc.status is None:
        return "Could not reach GHL (network)."
    return f"GHL returned an error ({exc.status})."
