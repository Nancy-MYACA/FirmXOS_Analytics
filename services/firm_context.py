"""
services/firm_context.py — Resolve the column catalog against one firm's GHL setup.

Each firm names some fields differently and has its own field ids, users
and pipeline ids. FirmContextBuilder turns the raw GHL metadata into a
FirmContext the mapper can use with plain dictionary lookups:
  * column key -> ordered GHL custom-field ids (option fields first, so a
    duplicate-named TEXT field only fills in when the dropdown is blank)
  * user id -> name (for the Intake / owner column)
  * pipeline id -> name, stage id -> name
  * pipeline column key -> matching pipeline ids (+ optional stage regex)

Field names are compared ignoring case and all whitespace, so the sheet's
"Status (Open/Closed/Pending)" finds GHL's "Status (Open / Closed / Pending)".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Pattern

from models.column import ColumnCatalog
from models.firm import Firm

_OPTION_TYPES = ("SINGLE_OPTIONS", "MULTIPLE_OPTIONS", "CHECKBOX", "RADIO")


def normalize_field_name(name: str) -> str:
    return re.sub(r"\s+", "", (name or "").lower())


@dataclass(frozen=True)
class PipelineRule:
    pipeline_ids: frozenset[str]
    stage_pattern: Optional[Pattern[str]] = None


@dataclass
class FirmContext:
    firm: Firm
    field_ids: dict[str, tuple[str, ...]] = field(default_factory=dict)
    users: dict[str, str] = field(default_factory=dict)
    pipeline_names: dict[str, str] = field(default_factory=dict)
    stage_names: dict[str, str] = field(default_factory=dict)
    pipeline_rules: dict[str, PipelineRule] = field(default_factory=dict)
    missing_columns: tuple[str, ...] = ()


class FirmContextBuilder:
    def __init__(self, catalog: ColumnCatalog):
        self._catalog = catalog
        # Compile regexes once; a bad regex in columns.json fails at startup.
        self._pipeline_patterns = {
            c.key: (
                re.compile(c.source.pipeline, re.IGNORECASE),
                re.compile(c.source.stage, re.IGNORECASE) if c.source.stage else None,
            )
            for c in catalog.of_kind("pipeline")
        }

    def build(self, firm: Firm, custom_fields: list[dict], users: dict[str, str], pipelines: list[dict]) -> FirmContext:
        ctx = FirmContext(firm=firm, users=dict(users))
        missing: list[str] = []

        by_name: dict[str, list[dict]] = {}
        for f in custom_fields:
            by_name.setdefault(normalize_field_name(f.get("name", "")), []).append(f)

        for column in self._catalog.of_kind("field"):
            ids: list[str] = []
            for name in firm.field_names_for(column.key, column.source.fields):
                matches = by_name.get(normalize_field_name(name)) or []
                for match in sorted(matches, key=lambda f: 0 if f.get("dataType") in _OPTION_TYPES else 1):
                    if match.get("id") and match["id"] not in ids:
                        ids.append(match["id"])
                if ids and not column.source.combine:
                    break   # first name that exists wins (combine columns read them all)
            if ids:
                ctx.field_ids[column.key] = tuple(ids)
            else:
                missing.append(column.key)

        for p in pipelines:
            ctx.pipeline_names[p["id"]] = p.get("name", "")
            for s in p.get("stages") or []:
                ctx.stage_names[s["id"]] = s.get("name", "")

        for key, (pipeline_re, stage_re) in self._pipeline_patterns.items():
            ids = frozenset(pid for pid, name in ctx.pipeline_names.items() if pipeline_re.search(name))
            if ids:
                ctx.pipeline_rules[key] = PipelineRule(pipeline_ids=ids, stage_pattern=stage_re)
            else:
                missing.append(key)

        ctx.missing_columns = tuple(missing)
        return ctx
