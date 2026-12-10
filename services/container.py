"""
services/container.py — Wires the app's objects together in one place.

Controllers ask the container for services instead of constructing them,
so each class depends on what it is given (dependency inversion) and tests
can build a container around an in-memory CaseSource.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from flask import Flask, current_app

from models.clio.client import ClioTokenProvider, ReadOnlyClioClient
from models.clio.repository import ClioAccountRepository
from models.column import CatalogError, ColumnCatalog
from models.firm import Firm, FirmRegistry
from models.ghl.client import ReadOnlyGhlClient
from models.ghl.repository import GhlLocationRepository
from models.intake.ghl_reports_repository import GhlReportsRepository
from models.intake.referral_config_repository import ReferralConfigRepository
from models.user import AppUserRepository
from services.auth_service import AuthService
from services.case_mapper import CaseMapper
from services.case_service import CaseService, CategoryCanonicalizer
from services.case_source import CaseSource, ClioCaseSource, GhlCaseSource, RoutingCaseSource
from services.clio_mapper import ClioCaseMapper, ClioContextBuilder
from services.export_service import CsvExporter, ExportService, XlsxExporter
from services.filter_service import CaseFilter, FilterOptionsBuilder, FilterParser
from services.firm_context import FirmContextBuilder
from services.intake.cache import TTLCache
from services.intake.clio_status import NullClioStatusProvider
from services.intake.contact_cache import CachedContactSource
from services.intake.new_leads_service import NewLeadsService
from services.intake.pipeline_stage_service import PipelineStageService
from services.presenter import CasePresenter
from services.settlement_reduction_service import SettlementReductionService, SettlementReductionSpec
from services.summary_service import SummaryService, SummarySpec
from services.table_service import TableService

_EXTENSION_KEY = "case_dashboard"


@dataclass
class Container:
    catalog: ColumnCatalog
    firms: FirmRegistry
    cases: CaseService
    filter_parser: FilterParser
    case_filter: CaseFilter
    options: FilterOptionsBuilder
    summary: SummaryService
    table: TableService
    presenter: CasePresenter
    exports: ExportService
    auth: AuthService
    users: AppUserRepository
    new_leads: NewLeadsService
    pipeline_stages: PipelineStageService
    settlement_reductions: SettlementReductionService


def build_container(config, source: CaseSource | None = None, firms: FirmRegistry | None = None,
                    ghl_repository_for: Callable[[Firm], GhlLocationRepository] | None = None) -> Container:
    catalog = ColumnCatalog.from_file(Path(config["COLUMNS_FILE"]))
    firms = firms or FirmRegistry.from_file(Path(config["FIRMS_FILE"]))
    summary_spec = SummarySpec.from_file(Path(config["SUMMARY_FILE"]), catalog)
    for firm in firms.all:   # a typo in firms.json fails at startup, not silently
        unknown = sorted(k for k in list(firm.clio_fields) + list(firm.field_overrides)
                         + [p for spec in firm.clio_fields.values() for p in spec.sum] if not catalog.has(k))
        if unknown:
            raise CatalogError(f"firms.json: firm {firm.key!r} maps unknown columns {unknown}")

    def repository_for(firm: Firm) -> GhlLocationRepository:
        client = ReadOnlyGhlClient(
            api_key=firm.api_key,
            base_url=config["GHL_BASE_URL"],
            api_version=config["GHL_API_VERSION"],
            timeout_seconds=config["GHL_TIMEOUT_SECONDS"],
            max_retry_seconds=config["GHL_MAX_RETRY_SECONDS"],
        )
        return GhlLocationRepository(client, firm.location_id, config["GHL_PAGE_LIMIT"], config["GHL_MAX_WORKERS"])

    ghl_repository_for = ghl_repository_for or repository_for

    if source is None:
        def clio_repository_for(firm: Firm) -> ClioAccountRepository:
            tokens = ClioTokenProvider(firm.clio_token_url)
            return ClioAccountRepository(ReadOnlyClioClient(tokens, base_url=config["CLIO_API_URL"]))

        source = RoutingCaseSource({
            "ghl": GhlCaseSource(ghl_repository_for, FirmContextBuilder(catalog), CaseMapper(catalog)),
            "clio": ClioCaseSource(clio_repository_for, ClioContextBuilder(catalog), ClioCaseMapper(catalog)),
        })

    presenter = CasePresenter(catalog, config["GHL_APP_URL"], config["CLIO_APP_URL"])
    users = AppUserRepository(config["APP_PERMISSION_KEY"])
    new_leads, pipeline_stages = _intake_reports(config, firms, ghl_repository_for)
    return Container(
        catalog=catalog,
        firms=firms,
        cases=CaseService(source, firms, CategoryCanonicalizer(catalog), ttl_seconds=config["CACHE_TTL_SECONDS"]),
        filter_parser=FilterParser(catalog),
        case_filter=CaseFilter(catalog),
        options=FilterOptionsBuilder(catalog),
        summary=SummaryService(catalog, summary_spec),
        table=TableService(catalog, presenter),
        presenter=presenter,
        exports=ExportService([CsvExporter(catalog, presenter), XlsxExporter(catalog, presenter)]),
        auth=AuthService(users),
        users=users,
        new_leads=new_leads,
        pipeline_stages=pipeline_stages,
        settlement_reductions=SettlementReductionService(
            catalog, SettlementReductionSpec.from_file(Path(config["SETTLEMENT_REDUCTIONS_FILE"]), catalog), presenter),
    )


def _intake_reports(config, firms: FirmRegistry, repository_for) -> tuple[NewLeadsService, PipelineStageService]:
    """The New Leads and Pipeline & Stage tabs (GHL firms only — Legacy Zentory and Legacy DTL have no GHL)."""
    def ghl_firms() -> list[Firm]:
        return [f for f in firms.all if f.source == "ghl"]

    cache = TTLCache(config["CACHE_TTL_SECONDS"], config["INTAKE_MIN_REFRESH_SECONDS"])
    reports = GhlReportsRepository(repository_for)
    contacts = CachedContactSource(reports, cache)   # both tabs share one contact pull per TTL
    tz_name = config["REPORT_TIMEZONE"]
    new_leads = NewLeadsService(
        ghl_firms, contacts, ReferralConfigRepository(Path(config["REFERRAL_ALIASES_FILE"])),
        cache, ZoneInfo(tz_name), tz_name)
    pipeline_stages = PipelineStageService(ghl_firms, contacts, reports, NullClioStatusProvider(), cache)
    return new_leads, pipeline_stages


def register_container(app: Flask, container: Container) -> None:
    app.extensions[_EXTENSION_KEY] = container


def container() -> Container:
    return current_app.extensions[_EXTENSION_KEY]
