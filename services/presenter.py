"""
services/presenter.py — How a typed Case value is shown to people.

Shared by the table API, the detail drawer and the CSV export so the same
value always reads the same way everywhere.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from models.case import Case, StageRef
from models.column import ColumnCatalog, ColumnDef


def format_money(value: float) -> str:
    return f"${value:,.2f}" if value % 1 else f"${value:,.0f}"


def format_value(column: ColumnDef, value: Any) -> str:
    if value is None or value == "" or value == ():
        return ""
    if column.type == "pipeline":
        return " | ".join(ref.display for ref in value if isinstance(ref, StageRef))
    if isinstance(value, date):
        return value.strftime("%m/%d/%Y")
    if column.type == "money" and isinstance(value, (int, float)):
        return format_money(float(value))
    if isinstance(value, float):
        return f"{value:,.0f}" if value.is_integer() else f"{value:,.2f}"
    return str(value)


SOURCE_LABELS = {"ghl": "GHL", "clio": "Clio"}


class CasePresenter:
    def __init__(self, catalog: ColumnCatalog, ghl_app_url: str, clio_app_url: str = "https://app.clio.com"):
        self._catalog = catalog
        self._ghl_app_url = ghl_app_url.rstrip("/")
        self._clio_app_url = clio_app_url.rstrip("/")

    def record_url(self, case: Case) -> str:
        """Link to the record in the system it came from (opens there; the dashboard never writes)."""
        if case.source == "clio":
            return f"{self._clio_app_url}/nc/#/matters/{case.id}"
        return f"{self._ghl_app_url}/v2/location/{case.location_id}/contacts/detail/{case.id}"

    def row(self, case: Case) -> dict:
        return {
            "id": case.id,
            "firm": case.firm_key,
            "url": self.record_url(case),
            "cells": {c.key: format_value(c, case.values.get(c.key)) for c in self._catalog.columns},
        }

    def detail(self, case: Case) -> dict:
        sections = []
        for section in self._catalog.sections:
            fields = []
            for column in section.columns:
                value = case.values.get(column.key)
                item = {"key": column.key, "label": column.label, "value": format_value(column, value)}
                if column.type == "pipeline":
                    item["stages"] = [
                        {"pipeline": r.pipeline, "stage": r.stage, "status": r.status} for r in value or ()
                    ]
                fields.append(item)
            sections.append({"key": section.key, "label": section.label, "fields": fields})
        return {
            "id": case.id,
            "firm": case.firm_key,
            "firm_label": case.firm_label,
            "url": self.record_url(case),
            "source_label": SOURCE_LABELS.get(case.source, case.source),
            "issues": sorted(case.issues),
            "sections": sections,
        }
