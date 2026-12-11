"""
services/settlement_reduction_service.py — The Settlement and Reductions tab.

Question it answers: "In <month> we settled $X across N cases — how many of those have
finished reductions, in which month, and how many are still pending?"

  * A case joins a month's settlement group when one of its settled amounts (Settlement,
    UM — see mappings/settlement_reductions.json) is dated in that month. Its amount for
    that month is only the parts dated in it, so month totals match Cases Overview's
    "Settlement or UM Date" filter + Total Amount card.
  * Reduction state of the case:
      complete (dated)   — has a Reduction Complete Date (earliest "Reductions Complete …" stamp)
      complete (undated) — Client / File Status is a "reductions complete" status but GHL has no
                           stamp (stamping started 2026-10-08, so older completions have no date)
      pending            — everything else
Single job: turn already-loaded Cases into the tab's numbers. No HTTP, no caching.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import median
from typing import Callable, Iterable, Optional, Sequence

from models.case import Case
from models.column import CatalogError, ColumnCatalog
from services.filter_service import BLANK, BLANK_LABEL, values_for_filter
from services.presenter import CasePresenter, format_value

DATED, UNDATED, PENDING = "dated", "undated", "pending"
EARLIER = "earlier"   # matrix column for a completion dated before the year being viewed
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def normalize_status(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_label(key: str) -> str:
    year, month = key.split("-")
    return f"{_MONTHS[int(month) - 1]} {year}"


def months_between(start: str, end: str) -> list[str]:
    y, m = int(start[:4]), int(start[5:])
    out = []
    while f"{y:04d}-{m:02d}" <= end:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


@dataclass(frozen=True)
class AmountPart:
    column: str
    date: str
    label: str


@dataclass(frozen=True)
class SettlementReductionSpec:
    status_column: str
    complete_date_column: str
    complete_statuses: tuple[str, ...]
    parts: tuple[AmountPart, ...]
    filters: tuple[str, ...] = ()
    filter_labels: tuple[tuple[str, str], ...] = ()   # optional label per filter (else the column's)

    @property
    def complete_keys(self) -> frozenset[str]:
        return frozenset(normalize_status(s) for s in self.complete_statuses)

    @classmethod
    def from_file(cls, path: Path, catalog: ColumnCatalog) -> "SettlementReductionSpec":
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        spec = cls(
            status_column=raw["status_column"],
            complete_date_column=raw["complete_date_column"],
            complete_statuses=tuple(raw.get("complete_statuses") or ()),
            parts=tuple(AmountPart(p["column"], p["date"], p.get("label") or p["column"]) for p in raw["parts"]),
            filters=tuple(raw.get("filters") or ()),
            filter_labels=tuple((raw.get("filter_labels") or {}).items()),
        )
        spec._validate(catalog)
        return spec

    def _validate(self, catalog: ColumnCatalog) -> None:
        def need(key: str, ctype: str) -> None:
            col = catalog.get(key)
            if col is None or col.type != ctype:
                raise CatalogError(f"settlement_reductions.json: {key!r} must be a {ctype} column in columns.json")
        need(self.complete_date_column, "date")
        if catalog.get(self.status_column) is None:
            raise CatalogError(f"settlement_reductions.json: unknown status column {self.status_column!r}")
        if not self.parts:
            raise CatalogError("settlement_reductions.json: at least one amount part is required")
        for part in self.parts:
            need(part.column, "money")
            need(part.date, "date")
        for key in self.filters:
            col = catalog.get(key)
            if col is None or col.filter != "multi":
                raise CatalogError(f"settlement_reductions.json: filter {key!r} must be a multi-select column")


@dataclass(frozen=True)
class _Membership:
    """One case's place in one settlement month."""
    case: Case
    month: str
    settled_on: date              # earliest part date inside that month
    amount: float
    parts: dict
    state: str
    completed_on: Optional[date]
    status: str


class SettlementReductionService:
    def __init__(self, catalog: ColumnCatalog, spec: SettlementReductionSpec, presenter: CasePresenter,
                 today: Callable[[], date] = date.today):
        self._catalog = catalog
        self._spec = spec
        self._presenter = presenter
        self._today = today
        self._complete = spec.complete_keys

    # ── Public ──────────────────────────────────────────────────────────────
    def build(self, cases: Sequence[Case], year: Optional[int] = None,
              year_pool: Optional[Sequence[Case]] = None) -> dict:
        """year_pool: the cases that decide the Year list and the default year (the page passes the
        cases before the Case Manager / State filters, so picking a case manager never moves the year)."""
        members = [m for case in cases for m in self._memberships(case)]
        pool = cases if year_pool is None else year_pool
        years = sorted({int(m.month[:4]) for case in pool for m in self._memberships(case)})
        today_month = month_key(self._today())
        year = self.resolve_year(pool, year)
        in_year = [m for m in members if m.month.startswith(f"{year:04d}-")]
        row_months = [f"{year:04d}-{i:02d}" for i in range(1, 13)]
        # Matrix columns: first month in the year with a completion -> this month (or a later
        # completion). Months before the first stamp would only be empty columns.
        done_months = [month_key(m.completed_on) for m in in_year if m.completed_on]
        last_col = max([today_month] + done_months)
        first_col = min([k for k in done_months if k >= row_months[0]] or [min(today_month, row_months[-1])])
        columns = months_between(first_col, last_col)
        has_earlier = any(m.completed_on and month_key(m.completed_on) < row_months[0] for m in in_year)

        by_month: dict[str, list[_Membership]] = defaultdict(list)
        for m in in_year:
            by_month[m.month].append(m)

        return {
            "year": year,
            "years": years or [year],
            "today_month": today_month,
            "parts": [p.label for p in self._spec.parts],
            "complete_statuses": list(self._spec.complete_statuses),
            "columns": ([{"key": EARLIER, "label": "Earlier"}] if has_earlier else [])
                       + [{"key": c, "label": month_label(c)} for c in columns],
            "months": [self._month_row(key, by_month.get(key, []), today_month) for key in row_months],
            "completed_in_month": self._throughput(members, columns),
            "totals": self._totals(in_year),
            "statuses": self._statuses(in_year),
            "cases": [self._case_row(m) for m in sorted(in_year, key=lambda m: (m.month, m.settled_on, m.case.firm_label))],
            "stamps_since": self._first_stamp(cases),
            "quality": self._quality(cases, in_year),
        }

    @property
    def filter_columns(self) -> tuple[str, ...]:
        return self._spec.filters

    def resolve_year(self, cases: Sequence[Case], year: Optional[int]) -> int:
        """The year build() will show: the one asked for if it has settlements, else this year
        (or the latest year with settlements)."""
        years = sorted({int(m.month[:4]) for case in cases for m in self._memberships(case)})
        if year in years:
            return year
        current = self._today().year
        return current if current in years or not years else years[-1]

    def facet_options(self, cases: Iterable[Case], year: int, column_key: str) -> dict:
        """Values (with case counts) for one filter, over the cases settled in `year`."""
        column = self._catalog.get(column_key)
        counts: Counter = Counter()
        prefix = f"{year:04d}-"
        for case in cases:
            if any(m.month.startswith(prefix) for m in self._memberships(case)):
                counts.update(values_for_filter(case, column))
        blank = counts.pop(BLANK, 0)
        items = [{"value": v, "label": v, "count": n} for v, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        if blank:
            items.append({"value": BLANK, "label": BLANK_LABEL, "count": blank})
        return {"key": column_key, "label": self.filter_label(column_key), "options": items}

    def filter_label(self, column_key: str) -> str:
        return dict(self._spec.filter_labels).get(column_key) or self._catalog.get(column_key).label

    # ── Per case ────────────────────────────────────────────────────────────
    def _state(self, case: Case) -> tuple[str, Optional[date], str]:
        completed_on = case.get(self._spec.complete_date_column)
        completed_on = completed_on if isinstance(completed_on, date) else None
        status = str(case.get(self._spec.status_column) or "").strip()
        if completed_on:
            return DATED, completed_on, status
        if normalize_status(status) in self._complete:
            return UNDATED, None, status
        return PENDING, None, status

    def _memberships(self, case: Case) -> list[_Membership]:
        dated: dict[str, list[tuple[AmountPart, date, float]]] = defaultdict(list)
        for part in self._spec.parts:
            on = case.get(part.date)
            if not isinstance(on, date):
                continue
            amount = case.get(part.column)
            dated[month_key(on)].append((part, on, float(amount) if isinstance(amount, (int, float)) else 0.0))
        if not dated:
            return []
        state, completed_on, status = self._state(case)
        out = []
        for key, items in dated.items():
            parts = {p.label: 0.0 for p in self._spec.parts}
            for part, _, amount in items:
                parts[part.label] += amount
            out.append(_Membership(case=case, month=key, settled_on=min(on for _, on, _ in items),
                                   amount=sum(parts.values()), parts=parts, state=state,
                                   completed_on=completed_on, status=status))
        return out

    # ── Aggregates ──────────────────────────────────────────────────────────
    @staticmethod
    def _bucket(items: Iterable[_Membership]) -> dict:
        items = list(items)
        return {"cases": len(items), "amount": round(sum(m.amount for m in items), 2)}

    def _month_row(self, key: str, items: list[_Membership], today_month: str) -> dict:
        parts = {p.label: round(sum(m.parts.get(p.label, 0.0) for m in items), 2) for p in self._spec.parts}
        by_col: dict[str, list[_Membership]] = defaultdict(list)
        for m in items:
            if m.state == DATED:
                col = month_key(m.completed_on)
                by_col[EARLIER if col < key[:4] + "-01" else col].append(m)
        dated = [m for m in items if m.state == DATED]
        days = [(m.completed_on - m.settled_on).days for m in dated if m.completed_on >= m.settled_on]
        complete = [m for m in items if m.state != PENDING]
        return {
            "key": key,
            "label": month_label(key),
            "future": key > today_month,
            **self._bucket(items),
            "parts": parts,
            "complete": self._bucket(complete),
            "dated": self._bucket(dated),
            "same_month": self._bucket(m for m in dated if month_key(m.completed_on) == key),
            "undated": self._bucket(m for m in items if m.state == UNDATED),
            "pending": self._bucket(m for m in items if m.state == PENDING),
            "by_complete_month": {col: self._bucket(ms) for col, ms in sorted(by_col.items())},
            "pct_complete": round(100.0 * len(complete) / len(items), 1) if items else None,
            "median_days": median(days) if days else None,
        }

    @staticmethod
    def _throughput(members: list[_Membership], columns: list[str]) -> dict:
        """Per calendar month: cases settled in ANY month (any year) whose reductions finished in it.
        Each case counts once, with everything it settled for."""
        amount: dict[tuple, float] = defaultdict(float)
        finished: dict[tuple, str] = {}
        for m in members:
            ident = (m.case.firm_key, m.case.id)
            amount[ident] += m.amount
            if m.state == DATED:
                finished[ident] = month_key(m.completed_on)
        out = {col: {"cases": 0, "amount": 0.0} for col in columns}
        for ident, col in finished.items():
            if col in out:
                out[col]["cases"] += 1
                out[col]["amount"] = round(out[col]["amount"] + amount[ident], 2)
        return out

    def _totals(self, items: list[_Membership]) -> dict:
        """Year totals count each case once (a case settled in two months of the year — e.g. BI in
        March, UM in May — is one case with both amounts)."""
        unique: dict[tuple, _Membership] = {}
        amount_of: dict[tuple, float] = defaultdict(float)
        first_settled: dict[tuple, date] = {}
        for m in items:
            ident = (m.case.firm_key, m.case.id)
            unique.setdefault(ident, m)
            amount_of[ident] += m.amount
            first_settled[ident] = min(first_settled.get(ident, m.settled_on), m.settled_on)
        cases = list(unique.values())

        def ident_of(m: _Membership) -> tuple:
            return (m.case.firm_key, m.case.id)

        def bucket(ms):
            ms = list(ms)
            return {"cases": len(ms), "amount": round(sum(amount_of[ident_of(m)] for m in ms), 2)}

        dated = [m for m in cases if m.state == DATED]
        days = [d for d in ((m.completed_on - first_settled[ident_of(m)]).days for m in dated) if d >= 0]
        return {
            **bucket(cases),
            "parts": {p.label: round(sum(m.parts.get(p.label, 0.0) for m in items), 2) for p in self._spec.parts},
            "complete": bucket(m for m in cases if m.state != PENDING),
            "dated": bucket(dated),
            "undated": bucket(m for m in cases if m.state == UNDATED),
            "pending": bucket(m for m in cases if m.state == PENDING),
            "pct_complete": round(100.0 * sum(1 for m in cases if m.state != PENDING) / len(cases), 1) if cases else None,
            "median_days": median(days) if days else None,
            "firms": dict(Counter(m.case.firm_label for m in cases).most_common()),
        }

    def _statuses(self, items: list[_Membership]) -> list[dict]:
        """Client / File Status x settlement month (counts), complete statuses first."""
        table: dict[str, Counter] = defaultdict(Counter)
        amounts: dict[str, float] = defaultdict(float)
        for m in items:
            label = m.status or "(Blank)"
            table[label][m.month] += 1
            amounts[label] += m.amount
        rows = [{"status": s, "complete": normalize_status(s) in self._complete, "by_month": dict(c),
                 "cases": sum(c.values()), "amount": round(amounts[s], 2)} for s, c in table.items()]
        return sorted(rows, key=lambda r: (not r["complete"], -r["cases"], r["status"].casefold()))

    def _case_row(self, m: _Membership) -> dict:
        case = m.case
        matter = self._catalog.get("matter_number")
        return {
            "id": case.id,
            "source": case.source,
            "firm": case.firm_label,
            "name": str(case.get("client_name") or ""),
            "matter": format_value(matter, case.get("matter_number")) if matter else "",
            "url": self._presenter.record_url(case),
            "month": m.month,
            "settled_on": m.settled_on.isoformat(),
            "amount": round(m.amount, 2),
            "parts": {k: round(v, 2) for k, v in m.parts.items() if v},
            "state": m.state,
            "completed_on": m.completed_on.isoformat() if m.completed_on else None,
            "complete_month": (EARLIER if month_key(m.completed_on) < m.month[:4] + "-01" else month_key(m.completed_on))
                              if m.completed_on else None,
            "status": m.status,
            "specialist": str(case.get("reduction_specialist") or ""),
            "case_manager": str(case.get("case_manager") or ""),
            "accident_state": str(case.get("state") or ""),   # "state" is the reduction state above
        }

    def _first_stamp(self, cases: Iterable[Case]) -> Optional[str]:
        dates = [c.get(self._spec.complete_date_column) for c in cases]
        dates = [d for d in dates if isinstance(d, date)]
        return min(dates).isoformat() if dates else None

    def _quality(self, cases: Sequence[Case], in_year: list[_Membership]) -> list[dict]:
        """Things that make a number less certain — shown under the tables, never silently dropped."""
        def has_amount(c: Case) -> bool:
            return any(isinstance(c.get(p.column), (int, float)) and c.get(p.column) for p in self._spec.parts)

        def has_date(c: Case) -> bool:
            return any(isinstance(c.get(p.date), date) for p in self._spec.parts)

        no_date = sum(1 for c in cases if has_amount(c) and not has_date(c))
        seen = {}
        for m in in_year:
            seen.setdefault(m.case.firm_key + m.case.id, m)
        no_amount = sum(1 for m in in_year if not m.amount)
        stamped_not_complete = sum(1 for m in seen.values()
                                   if m.state == DATED and normalize_status(m.status) not in self._complete)
        before = sum(1 for m in in_year if m.completed_on and m.completed_on < m.settled_on)
        rows = [
            ("Settled with no amount (counted as $0)", no_amount),
            ("Have a Reduction Complete Date but the current status is not a complete status (counted as complete)",
             stamped_not_complete),
            ("Reduction Complete Date is before the settlement date", before),
            ("Have a settlement amount but no settlement / UM date (not in any month, all years)", no_date),
        ]
        return [{"label": label, "count": count} for label, count in rows if count]
