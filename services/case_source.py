"""
services/case_source.py — Where cases come from.

CaseSource is the abstraction CaseService depends on (dependency
inversion). Production implementations:
  * GhlCaseSource   — a GHL sub-account: metadata + case contacts -> Cases
  * ClioCaseSource  — a Clio account with no GHL (Legacy Zentory, Legacy DTL): matters -> Cases
  * RoutingCaseSource — sends each firm to the right one by firm.source
Tests use in-memory doubles with the same interface.
"""

from __future__ import annotations

import dataclasses
import logging
import time
from dataclasses import dataclass
from typing import Callable, Protocol

from models.case import Case, FirmLoadStatus
from models.firm import Firm
from models.clio.client import ClioApiError
from models.clio.repository import ClioAccountRepository
from models.ghl.client import GhlApiError
from models.ghl.repository import GhlLocationRepository
from services.case_mapper import CaseMapper
from services.clio_mapper import ClioCaseMapper, ClioContextBuilder, contact_ids_in
from services.firm_context import FirmContextBuilder

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FirmLoadResult:
    cases: list[Case]
    status: FirmLoadStatus


class CaseSource(Protocol):
    def load_firm(self, firm: Firm) -> FirmLoadResult: ...


RepositoryFactory = Callable[[Firm], GhlLocationRepository]
ClioRepositoryFactory = Callable[[Firm], ClioAccountRepository]


class GhlCaseSource:
    def __init__(self, repository_factory: RepositoryFactory, context_builder: FirmContextBuilder, mapper: CaseMapper):
        self._repository_factory = repository_factory
        self._context_builder = context_builder
        self._mapper = mapper

    def load_firm(self, firm: Firm) -> FirmLoadResult:
        started = time.monotonic()
        if not firm.is_configured:
            return _not_configured(firm)
        try:
            repo = self._repository_factory(firm)
            ctx = self._context_builder.build(firm, repo.custom_fields(), repo.users(), repo.pipelines())
            fetched = repo.contacts_with_tag(firm.case_tag)
            cases = [self._mapper.map(contact, ctx) for contact in fetched.contacts]
        except GhlApiError as exc:
            log.error("Loading %s failed: %s", firm.label, exc)
            return _failed(firm, started, _friendly_error(exc))
        except Exception:  # noqa: BLE001 — one firm's bad data must not take down the others
            log.exception("Unexpected error loading %s", firm.label)
            return _failed(firm, started, "Unexpected error while reading this firm (see server log).")

        return FirmLoadResult(cases, FirmLoadStatus(
            firm.key, firm.label, ok=True, configured=True,
            case_count=len(cases), seconds=time.monotonic() - started,
            complete=fetched.complete, missing_columns=ctx.missing_columns,
        ))


class ClioCaseSource:
    """Every matter in a Clio account (Clio has no case tag; the Status filter narrows it)."""

    def __init__(self, repository_factory: ClioRepositoryFactory, context_builder: ClioContextBuilder,
                 mapper: ClioCaseMapper):
        self._repository_factory = repository_factory
        self._context_builder = context_builder
        self._mapper = mapper

    def load_firm(self, firm: Firm) -> FirmLoadResult:
        started = time.monotonic()
        if not firm.is_configured:
            return _not_configured(firm)
        try:
            repo = self._repository_factory(firm)
            ctx = self._context_builder.build(firm, repo.matter_custom_fields())
            fetched = repo.matters()
            ctx = with_contact_names(repo, ctx, fetched.matters, firm.label)
            cases = [self._mapper.map(matter, ctx) for matter in fetched.matters]
        except ClioApiError as exc:
            # The message is already safe (no links, no tokens).
            log.error("Loading %s from Clio failed: %s", firm.label, exc)
            return _failed(firm, started, str(exc))
        except Exception as exc:  # noqa: BLE001
            # No traceback on purpose: a requests error inside it could contain the broker link.
            log.error("Unexpected error loading %s from Clio (%s)", firm.label, type(exc).__name__)
            return _failed(firm, started, "Unexpected error while reading Clio (see server log).")

        return FirmLoadResult(cases, FirmLoadStatus(
            firm.key, firm.label, ok=True, configured=True,
            case_count=len(cases), seconds=time.monotonic() - started,
            complete=fetched.complete, missing_columns=ctx.missing_columns,
        ))


class RoutingCaseSource:
    """One CaseSource per system; each firm goes to the one its `source` names."""

    def __init__(self, sources: dict):
        self._sources = dict(sources)

    def load_firm(self, firm: Firm) -> FirmLoadResult:
        source = self._sources.get(firm.source)
        if source is None:
            return FirmLoadResult([], FirmLoadStatus(firm.key, firm.label, ok=False, configured=False,
                                                     error=f"No reader for source {firm.source!r}"))
        return source.load_firm(firm)


def with_contact_names(repo, ctx, matters: list[dict], firm_label: str):
    """Look up the names behind Contact-type field ids. Fails soft: if Clio won't give
    them, the matters still load and those values show blank + flagged."""
    ids = contact_ids_in(matters, ctx)
    if not ids:
        return ctx
    try:
        names = repo.contact_names(ids)
    except ClioApiError as exc:
        log.warning("Could not read contact names for %s from Clio: %s", firm_label, exc)
        names = {}
    return dataclasses.replace(ctx, contact_names=names)


def _failed(firm: Firm, started: float, message: str) -> FirmLoadResult:
    return FirmLoadResult([], FirmLoadStatus(
        firm.key, firm.label, ok=False, configured=True,
        seconds=time.monotonic() - started, error=message,
    ))


def _not_configured(firm: Firm) -> FirmLoadResult:
    return FirmLoadResult([], FirmLoadStatus(firm.key, firm.label, ok=False, configured=False,
                                             error=firm.missing_settings_hint))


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
