"""
models/column.py — The dashboard layout (sections + columns) from mappings/columns.json.

The catalog is the single description of "what the dashboard shows". The
mapper, filters, table, summary and exports all read it, so adding or
renaming a column is a JSON edit (open/closed principle).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

COLUMN_TYPES = frozenset({"text", "longtext", "category", "date", "money", "number", "pipeline"})
SOURCE_KINDS = frozenset({"firm", "contact_name", "owner", "field", "pipeline", "none"})
FILTER_KINDS = frozenset({"multi", "range", "presence"})
COMBINE_RULES = frozenset({"earliest"})


class CatalogError(ValueError):
    """Raised when columns.json is malformed — fails fast at startup."""


@dataclass(frozen=True)
class ColumnSource:
    kind: str
    fields: tuple[str, ...] = ()
    pipeline: Optional[str] = None
    stage: Optional[str] = None
    # "earliest": read EVERY listed field (not just the first that exists) and keep the
    # earliest date. Used for Reduction Complete Date, which GHL stamps per status.
    combine: Optional[str] = None

    @property
    def is_mapped(self) -> bool:
        return self.kind != "none"


@dataclass(frozen=True)
class ColumnDef:
    key: str
    label: str
    type: str
    section_key: str
    section_label: str
    source: ColumnSource
    filter: Optional[str] = None
    pinned: bool = False
    export_label: str = ""
    max_value: Optional[float] = None   # values above this are flagged implausible (number columns)

    def to_meta(self) -> dict:
        """Shape sent to the browser (no regexes or field ids)."""
        return {
            "key": self.key,
            "label": self.label,
            "type": self.type,
            "section": self.section_key,
            "filter": self.filter,
            "pinned": self.pinned,
            "mapped": self.source.is_mapped,
        }


@dataclass(frozen=True)
class DateGroup:
    """One date filter over several date columns: a case matches when ANY of them is in range.
    Example: "Settlement or UM Date" = settlement_date OR um_settlement_date."""

    key: str
    label: str
    section_key: str
    columns: tuple[str, ...]

    def to_meta(self) -> dict:
        return {"key": self.key, "label": self.label, "section": self.section_key, "columns": list(self.columns)}


@dataclass(frozen=True)
class Section:
    key: str
    label: str
    columns: tuple[ColumnDef, ...] = field(default_factory=tuple)

    def to_meta(self) -> dict:
        return {"key": self.key, "label": self.label, "columns": [c.key for c in self.columns]}


class ColumnCatalog:
    """Read-only, validated view of columns.json."""

    def __init__(self, sections: Iterable[Section], date_groups: Iterable[DateGroup] = ()):
        self._sections = tuple(sections)
        self._columns = tuple(c for s in self._sections for c in s.columns)
        self._by_key = {c.key: c for c in self._columns}
        if len(self._by_key) != len(self._columns):
            raise CatalogError("Duplicate column keys in columns.json")
        self._groups = tuple(date_groups)
        self._groups_by_key = {g.key: g for g in self._groups}
        section_keys = {s.key for s in self._sections}
        for group in self._groups:
            if group.key in self._by_key or len(self._groups_by_key) != len(self._groups):
                raise CatalogError(f"Date group key {group.key!r} clashes with another key")
            if group.section_key not in section_keys:
                raise CatalogError(f"Date group {group.key!r}: unknown section {group.section_key!r}")
            bad = [k for k in group.columns if k not in self._by_key or self._by_key[k].type != "date"]
            if bad or len(group.columns) < 2:
                raise CatalogError(f"Date group {group.key!r} needs 2+ date columns (problem: {bad})")

    # ── Construction ────────────────────────────────────────────────────────
    @classmethod
    def from_file(cls, path: Path) -> "ColumnCatalog":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

    @classmethod
    def from_dict(cls, data: dict) -> "ColumnCatalog":
        raw_sections = data.get("sections") or []
        label_counts: dict[str, int] = {}
        for s in raw_sections:
            for c in s.get("columns", []):
                label_counts[c["label"]] = label_counts.get(c["label"], 0) + 1

        sections = []
        for s in raw_sections:
            cols = tuple(cls._parse_column(c, s, label_counts) for c in s.get("columns", []))
            sections.append(Section(key=s["key"], label=s["label"], columns=cols))
        groups = [
            DateGroup(key=g["key"], label=g["label"], section_key=g["section"], columns=tuple(g["columns"]))
            for g in data.get("date_groups") or []
        ]
        return cls(sections, groups)

    @staticmethod
    def _parse_column(raw: dict, section: dict, label_counts: dict[str, int]) -> ColumnDef:
        key = raw.get("key")
        ctype = raw.get("type")
        src = raw.get("source") or {}
        kind = src.get("kind")
        filt = raw.get("filter")
        if not key or ctype not in COLUMN_TYPES:
            raise CatalogError(f"Column {key!r}: missing key or unknown type {ctype!r}")
        if kind not in SOURCE_KINDS:
            raise CatalogError(f"Column {key!r}: unknown source kind {kind!r}")
        if filt is not None and filt not in FILTER_KINDS:
            raise CatalogError(f"Column {key!r}: unknown filter {filt!r}")
        if kind == "field" and not src.get("fields"):
            raise CatalogError(f"Column {key!r}: source.fields is required for kind 'field'")
        if kind == "pipeline" and not src.get("pipeline"):
            raise CatalogError(f"Column {key!r}: source.pipeline regex is required for kind 'pipeline'")
        combine = src.get("combine")
        if combine is not None and (combine not in COMBINE_RULES or kind != "field" or ctype != "date"):
            raise CatalogError(f"Column {key!r}: combine {combine!r} needs a date column of kind 'field'")
        if filt == "range" and ctype != "date":
            raise CatalogError(f"Column {key!r}: range filters are only supported on date columns")

        label = raw["label"]
        # Duplicate labels across sections (e.g. "BI Claim" in Limits and in
        # Pipelines) get the section appended in exports so headers stay unique.
        export_label = label if label_counts.get(label, 0) == 1 else f"{label} ({section['label']})"
        return ColumnDef(
            key=key,
            label=label,
            type=ctype,
            section_key=section["key"],
            section_label=section["label"],
            source=ColumnSource(
                kind=kind,
                fields=tuple(src.get("fields") or ()),
                pipeline=src.get("pipeline"),
                stage=src.get("stage"),
                combine=combine,
            ),
            filter=filt,
            pinned=bool(raw.get("pinned")),
            export_label=export_label,
            max_value=float(raw["max"]) if raw.get("max") is not None else None,
        )

    # ── Queries ─────────────────────────────────────────────────────────────
    @property
    def sections(self) -> tuple[Section, ...]:
        return self._sections

    @property
    def columns(self) -> tuple[ColumnDef, ...]:
        return self._columns

    def get(self, key: str) -> Optional[ColumnDef]:
        return self._by_key.get(key)

    def has(self, key: str) -> bool:
        return key in self._by_key

    def filterable(self, kind: Optional[str] = None) -> tuple[ColumnDef, ...]:
        return tuple(c for c in self._columns if c.filter and (kind is None or c.filter == kind))

    def of_kind(self, kind: str) -> tuple[ColumnDef, ...]:
        return tuple(c for c in self._columns if c.source.kind == kind)

    @property
    def date_groups(self) -> tuple[DateGroup, ...]:
        return self._groups

    def date_group(self, key: str) -> Optional[DateGroup]:
        return self._groups_by_key.get(key)

    def to_meta(self) -> dict:
        return {
            "sections": [s.to_meta() for s in self._sections],
            "columns": {c.key: c.to_meta() for c in self._columns},
            "date_groups": [g.to_meta() for g in self._groups],
        }
