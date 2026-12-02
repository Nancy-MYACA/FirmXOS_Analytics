"""
services/container.py — Wires the app's objects together in one place.

Controllers ask the container for services instead of constructing them,
so each class depends on what it is given (dependency inversion) and tests
can build a container around an in-memory CaseSource.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flask import Flask, current_app

from models.clio.client import ClioTokenProvider, ReadOnlyClioClient
from models.clio.repository import ClioAccountRepository
from models.column import CatalogError, ColumnCatalog
from models.firm import Firm, FirmRegistry
from models.ghl.client import ReadOnlyGhlClient
from models.ghl.repository import GhlLocationRepository
from models.user import AppUserRepository
from services.auth_service import AuthService
from services.case_mapper import CaseMapper
from services.case_service import CaseService, CategoryCanonicalizer
from services.case_source import CaseSource, ClioCaseSource, GhlCaseSource, RoutingCaseSource
from services.clio_mapper import ClioCaseMapper, ClioContextBuilder
from services.export_service import CsvExporter, ExportService, XlsxExporter
from services.filter_service import CaseFilter, FilterOptionsBuilder, FilterParser
from services.firm_context import FirmContextBuilder
from services.presenter import CasePresenter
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


def build_container(config, source: CaseSource | None = None, firms: FirmRegistry | None = None) -> Container:
    catalog = ColumnCatalog.from_file(Path(config["COLUMNS_FILE"]))
    firms = firms or FirmRegistry.from_file(Path(config["FIRMS_FILE"]))
    summary_spec = SummarySpec.from_file(Path(config["SUMMARY_FILE"]), catalog)
    for firm in firms.all:   # a typo in firms.json fails at startup, not silently
        unknown = sorted(k for k in list(firm.clio_fields) + list(firm.field_overrides) if not catalog.has(k))
        if unknown:
            raise CatalogError(f"firms.json: firm {firm.key!r} maps unknown columns {unknown}")

    if source is None:
        def repository_for(firm: Firm) -> GhlLocationRepository:
            client = ReadOnlyGhlClient(
                api_key=firm.api_key,
                base_url=config["GHL_BASE_URL"],
                api_version=config["GHL_API_VERSION"],
                timeout_seconds=config["GHL_TIMEOUT_SECONDS"],
                max_retry_seconds=config["GHL_MAX_RETRY_SECONDS"],
            )
            return GhlLocationRepository(client, firm.location_id, config["GHL_PAGE_LIMIT"], config["GHL_MAX_WORKERS"])

        def clio_repository_for(firm: Firm) -> ClioAccountRepository:
            tokens = ClioTokenProvider(firm.clio_token_url)
            return ClioAccountRepository(ReadOnlyClioClient(tokens, base_url=config["CLIO_API_URL"]))

        source = RoutingCaseSource({
            "ghl": GhlCaseSource(repository_for, FirmContextBuilder(catalog), CaseMapper(catalog)),
            "clio": ClioCaseSource(clio_repository_for, ClioContextBuilder(catalog), ClioCaseMapper(catalog)),
        })

    presenter = CasePresenter(catalog, config["GHL_APP_URL"], config["CLIO_APP_URL"])
    users = AppUserRepository(config["APP_PERMISSION_KEY"])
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
    )


def register_container(app: Flask, container: Container) -> None:
    app.extensions[_EXTENSION_KEY] = container


def container() -> Container:
    return current_app.extensions[_EXTENSION_KEY]
