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
    q=<text>                search client name and matter # ("contains")
    q=<a, b, c>             a LIST (comma / semicolon / new line, or several numbers
                            separated by spaces): every entry must match a Matter #
                            EXACTLY (its number part, e.g. 2785 = "2785-Smith", never
                            12785); a non-numeric entry matches a client name.
                            Cases matching ANY entry are kept.

Which columns accept which filter comes from columns.json, so new filters
need no code here.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Mapping, Optional

from models.case import Case, StageRef
from models.column import ColumnCatalog, ColumnDef

BLANK = "__blank__"
BLANK_LABEL = "(Blank)"
SEARCH_KEYS = ("client_name", "matter_number")
SEARCH_MAX_CHARS = 100            # a single free-text search
LIST_MAX_CHARS = 6000             # a pasted list of matter numbers
LIST_MAX_ENTRIES = 500
_LIST_SEPARATORS = re.compile(r"[,;\n\r\t]+")
_LEADING_NUMBER = re.compile(r"0*(\d+)(?:[\s\-_/.]|$)")


def parse_search_list(text: str) -> tuple[str, ...]:
    """The entries of a list search, or () when `text` is an ordinary single search.

    A list is anything separated by commas, semicolons, new lines or tabs, or
    several plain numbers separated by spaces ("3166 2836 3281"). Entries are
    trimmed, a leading '#' is dropped, and repeats are removed (first one wins).
    """
    parts = [p.strip().lstrip("#").strip() for p in _LIST_SEPARATORS.split(text or "")]
    parts = [p for p in parts if p]
    if len(parts) == 1 and len(parts[0].split()) > 1 and all(t.lstrip("#").isdigit() for t in parts[0].split()):
        parts = [t.lstrip("#") for t in parts[0].split()]
    if len(parts) < 2 and not _LIST_SEPARATORS.search(text or ""):
        return ()
    unique: dict[str, str] = {}
    for part in parts:
        unique.setdefault(_entry_key(part), part)
    return tuple(unique.values())[:LIST_MAX_ENTRIES]


def _entry_key(entry: str) -> str:
    entry = entry.strip().casefold()
    return (entry.lstrip("0") or "0") if entry.isdigit() else entry


def matter_keys(value) -> set[str]:
    """Every exact form a Matter # answers to: the whole value, and its leading
    number without zeros ("02785-Smith" -> {"02785-smith", "2785"})."""
    text = "" if value is None else str(value).strip().casefold()
    if not text:
        return set()
    keys = {text}
    match = _LEADING_NUMBER.match(text)
    if match:
        keys.add(match.group(1).lstrip("0") or "0")
    return keys


@dataclass(frozen=True)
class FilterCriteria:
    multi: Mapping[str, frozenset[str]] = field(default_factory=dict)
    ranges: Mapping[str, tuple[Optional[date], Optional[date]]] = field(default_factory=dict)
    presence: Mapping[str, bool] = field(default_factory=dict)
    issues: frozenset[str] = frozenset()   # data-quality flags, e.g. "invalid:accident_date"
    search: str = ""
    matter_list: tuple[str, ...] = ()     # list search: exact Matter # (or client name) entries
    # date group key -> (member date columns, from, to): match if ANY member is in range
    group_ranges: Mapping[str, tuple[tuple[str, ...], Optional[date], Optional[date]]] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not (self.multi or self.ranges or self.presence or self.issues or self.search
                    or self.matter_list or self.group_ranges)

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
        raw_search = (args.get("q") or "").strip()[:LIST_MAX_CHARS]
        matter_list = parse_search_list(raw_search)
        search = "" if matter_list else raw_search[:SEARCH_MAX_CHARS]
        return FilterCriteria(multi=multi, ranges=ranges, presence=presence, issues=issues, search=search,
                              matter_list=matter_list, group_ranges=group_ranges)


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
        if criteria.matter_list and not self.list_entries_matched(case, criteria.matter_list):
            return False
        return True

    # ── List search (several Matter #s at once) ─────────────────────────────
    @staticmethod
    def list_entries_matched(case: Case, entries: tuple[str, ...]) -> list[str]:
        """The list entries this case answers to: exact Matter # (its number part), or —
        for a non-numeric entry — a client name containing it."""
        keys = matter_keys(case.values.get("matter_number"))
        name = str(case.values.get("client_name") or "").casefold()
        hits = []
        for entry in entries:
            key = _entry_key(entry)
            if key in keys or (not key.isdigit() and key in name):
                hits.append(entry)
        return hits

    def list_report(self, filtered: Iterable[Case], criteria: FilterCriteria) -> Optional[dict]:
        """How a list search went, for the banner above the client list: which entries
        found nothing, and which matched cases in more than one firm (same Matter # in
        DTL and Zentory, for example — pick a Firm to narrow it)."""
        entries = criteria.matter_list
        if not entries:
            return None
        firms_by_entry: dict[str, set[str]] = defaultdict(set)
        for case in filtered:
            for entry in self.list_entries_matched(case, entries):
                firms_by_entry[entry].add(case.firm_label)
        return {
            "entered": len(entries),
            "found": sum(1 for e in entries if e in firms_by_entry),
            "missing": [e for e in entries if e not in firms_by_entry],
            "in_several_firms": [
                {"entry": e, "firms": sorted(firms_by_entry[e])} for e in entries if len(firms_by_entry[e]) > 1
            ],
        }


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
