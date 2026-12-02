"""
services/filter_service.py — Parse filter query parameters and apply them to cases.

Query-string contract (shared by the table, summary and export endpoints,
so every view of the data is filtered identically):

    f.<column>=<value>      multi-select, repeat for several values
                            (use __blank__ to match cases with no value)
    <column>.from=YYYY-MM-DD / <column>.to=YYYY-MM-DD   date range (inclusive)
    <date group>.from / .to  same, over a date group: match if ANY of its dates is in range
                            (any_settlement_date = Settlement Date OR UM Date)
    <column>.has=yes|no     has a value / is blank
    issue=<kind>:<column>   cases with a data-quality flag (from the Data Quality panel)
    q=<text>                search client name and matter #

Which columns accept which filter comes from columns.json, so new filters
need no code here.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Mapping, Optional

from models.case import Case, StageRef
from models.column import ColumnCatalog, ColumnDef

BLANK = "__blank__"
BLANK_LABEL = "(Blank)"
SEARCH_KEYS = ("client_name", "matter_number")


@dataclass(frozen=True)
class FilterCriteria:
    multi: Mapping[str, frozenset[str]] = field(default_factory=dict)
    ranges: Mapping[str, tuple[Optional[date], Optional[date]]] = field(default_factory=dict)
    presence: Mapping[str, bool] = field(default_factory=dict)
    issues: frozenset[str] = frozenset()   # data-quality flags, e.g. "invalid:accident_date"
    search: str = ""
    # date group key -> (member date columns, from, to): match if ANY member is in range
    group_ranges: Mapping[str, tuple[tuple[str, ...], Optional[date], Optional[date]]] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not (self.multi or self.ranges or self.presence or self.issues or self.search or self.group_ranges)

    def window_for(self, date_key: str) -> Optional[tuple[Optional[date], Optional[date]]]:
        """The date range that currently applies to one date column: its own range filter,
        else a date-group filter it belongs to. None when that date isn't being filtered."""
        if date_key in self.ranges:
            return self.ranges[date_key]
        for members, start, end in self.group_ranges.values():
            if date_key in members:
                return (start, end)
        return None


def in_window(value, window: tuple[Optional[date], Optional[date]]) -> bool:
    start, end = window
    return isinstance(value, date) and not (start and value < start) and not (end and value > end)


def values_for_filter(case: Case, column: ColumnDef) -> set[str]:
    """The value(s) a case exposes to a multi-select filter."""
    value = case.values.get(column.key)
    if column.type == "pipeline":
        stages = {ref.stage for ref in value or () if isinstance(ref, StageRef)}
        return stages or {BLANK}
    if value is None or value == "":
        return {BLANK}
    return {str(value)}


class FilterParser:
    """Request args (a MultiDict) -> FilterCriteria. Unknown/invalid params are ignored."""

    def __init__(self, catalog: ColumnCatalog):
        self._catalog = catalog

    def parse(self, args) -> FilterCriteria:
        multi, ranges, presence = {}, {}, {}
        for column in self._catalog.filterable("multi"):
            values = frozenset(v for v in args.getlist(f"f.{column.key}") if v != "")
            if values:
                multi[column.key] = values
        for column in self._catalog.filterable("range"):
            start = _parse_iso(args.get(f"{column.key}.from"))
            end = _parse_iso(args.get(f"{column.key}.to"))
            if start or end:
                ranges[column.key] = (start, end)
        for column in self._catalog.filterable("presence"):
            flag = (args.get(f"{column.key}.has") or "").lower()
            if flag in ("yes", "no"):
                presence[column.key] = flag == "yes"
        group_ranges = {}
        for group in self._catalog.date_groups:
            start = _parse_iso(args.get(f"{group.key}.from"))
            end = _parse_iso(args.get(f"{group.key}.to"))
            if start or end:
                group_ranges[group.key] = (group.columns, start, end)
        issues = frozenset(
            i for i in args.getlist("issue")
            if i.partition(":")[0] in ("invalid", "implausible") and self._catalog.has(i.partition(":")[2])
        )
        search = (args.get("q") or "").strip()[:100]
        return FilterCriteria(multi=multi, ranges=ranges, presence=presence, issues=issues, search=search,
                              group_ranges=group_ranges)


class CaseFilter:
    def __init__(self, catalog: ColumnCatalog):
        self._catalog = catalog

    def apply(self, cases: Iterable[Case], criteria: FilterCriteria) -> list[Case]:
        if criteria.is_empty:
            return list(cases)
        needle = criteria.search.casefold()
        return [c for c in cases if self._matches(c, criteria, needle)]

    def _matches(self, case: Case, criteria: FilterCriteria, needle: str) -> bool:
        for key, wanted in criteria.multi.items():
            if not values_for_filter(case, self._catalog.get(key)) & wanted:
                return False
        for key, window in criteria.ranges.items():
            if not in_window(case.values.get(key), window):
                return False
        for members, start, end in criteria.group_ranges.values():
            if not any(in_window(case.values.get(k), (start, end)) for k in members):
                return False
        for key, wants_value in criteria.presence.items():
            if case.is_blank(key) == wants_value:
                return False
        if criteria.issues and not criteria.issues & case.issues:
            return False
        if needle:
            haystack = " ".join(str(case.values.get(k) or "") for k in SEARCH_KEYS).casefold()
            if needle not in haystack:
                return False
        return True


class FilterOptionsBuilder:
    """Distinct values (with counts) for every multi-select filter."""

    def __init__(self, catalog: ColumnCatalog):
        self._catalog = catalog

    def build(self, cases: Iterable[Case]) -> dict[str, list[dict]]:
        cases = list(cases)
        options = {}
        for column in self._catalog.filterable("multi"):
            counts: Counter = Counter()
            for case in cases:
                counts.update(values_for_filter(case, column))
            blank = counts.pop(BLANK, 0)
            items = [{"value": v, "label": v, "count": n} for v, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
            if blank:
                items.append({"value": BLANK, "label": BLANK_LABEL, "count": blank})
            options[column.key] = items
        return options


def _parse_iso(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None
