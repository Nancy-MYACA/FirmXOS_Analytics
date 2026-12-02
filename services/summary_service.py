"""
services/summary_service.py — The KPI strip, breakdown bars and data-quality list.

Driven by mappings/summary.json. Always computed on the filtered case list,
so every number matches the table underneath it, and every count carries
the filter that reproduces it (click a number -> see exactly those cases).
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from models.case import Case, CaseSnapshot
from models.column import CatalogError, ColumnCatalog
from services.filter_service import BLANK, BLANK_LABEL, FilterCriteria, in_window, values_for_filter

_ISSUE_LABELS = {"invalid": "Unreadable / impossible", "implausible": "Implausible"}


@dataclass(frozen=True)
class SummarySpec:
    distribution_cards: tuple[dict, ...]
    money_cards: tuple[dict, ...]          # {"column": money key, "date": its own date key (optional)}
    breakdowns: tuple[dict, ...]
    blank_checks: tuple[str, ...]

    @classmethod
    def from_file(cls, path: Path, catalog: ColumnCatalog) -> "SummarySpec":
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        spec = cls(
            distribution_cards=tuple(data.get("distribution_cards") or ()),
            money_cards=tuple(m if isinstance(m, dict) else {"column": m} for m in data.get("money_cards") or ()),
            breakdowns=tuple(data.get("breakdowns") or ()),
            blank_checks=tuple(data.get("blank_checks") or ()),
        )
        spec._validate(catalog)
        return spec

    def _validate(self, catalog: ColumnCatalog) -> None:
        keys = [c["column"] for c in self.distribution_cards] + [m["column"] for m in self.money_cards]
        keys += [m["date"] for m in self.money_cards if m.get("date")]
        keys += [k for m in self.money_cards for p in m.get("parts") or () for k in (p["column"], p["date"])]
        keys += [b["column"] for b in self.breakdowns] + list(self.blank_checks)
        unknown = sorted({k for k in keys if not catalog.has(k)})
        if unknown:
            raise CatalogError(f"summary.json references unknown columns: {unknown}")


class SummaryService:
    def __init__(self, catalog: ColumnCatalog, spec: SummarySpec):
        self._catalog = catalog
        self._spec = spec

    def build(self, cases: Sequence[Case], snapshot: CaseSnapshot, criteria: Optional[FilterCriteria] = None) -> dict:
        criteria = criteria or FilterCriteria()
        total = len(cases)
        return {
            "total": total,
            "cards": [self._distribution(cases, card, snapshot) for card in self._spec.distribution_cards],
            "date_splits": [self._date_split(cases, key, criteria) for key in criteria.group_ranges],
            "money": [self._money(cases, card, criteria) for card in self._spec.money_cards],
            "breakdowns": [self._breakdown(cases, b["column"], int(b.get("top", 10))) for b in self._spec.breakdowns],
            "quality": self._quality(cases, snapshot),
        }

    # ── Cards ───────────────────────────────────────────────────────────────
    def _distribution(self, cases: Sequence[Case], card: dict, snapshot: CaseSnapshot) -> dict:
        column = self._catalog.get(card["column"])
        counts = self._count(cases, column.key)
        order = list(card.get("order") or [])
        rest = sorted((v for v in counts if v not in order and v != BLANK), key=lambda v: (-counts[v], v))
        tones = card.get("tones", {})
        items = [self._item(v, v, counts.get(v, 0), len(cases), tones.get(v, "info")) for v in order + rest]
        if counts.get(BLANK) and not card.get("hide_blank"):
            items.append(self._item(BLANK, BLANK_LABEL, counts[BLANK], len(cases), card.get("blank_tone", "muted")))
        present = {c.firm_label for c in cases}
        return {
            "column": column.key,
            "title": card.get("title") or column.label,
            "items": items,
            "wide": bool(card.get("wide")),
            # only mention firms that are actually in the filtered view
            "missing_in": [f for f in snapshot.firms_missing(column.key) if f in present],
        }

    def _money(self, cases: Sequence[Case], card: dict, criteria: FilterCriteria) -> dict:
        key = card["column"]
        column = self._catalog.get(key)
        parts = card.get("parts") or ()
        windows = {p["date"]: criteria.window_for(p["date"]) for p in parts}
        if any(w is not None for w in windows.values()):
            return self._money_from_parts(cases, key, column.label, parts, windows)
        date_key = card.get("date")
        window = criteria.window_for(date_key) if date_key else None
        # While its own date is being filtered, an amount only counts if that date is in range:
        # a case matched because its UM settled this month must not add its main settlement too.
        counted = [c for c in cases if window is None or in_window(c.values.get(date_key), window)]
        amounts = [float(c.values[key]) for c in counted if isinstance(c.values.get(key), (int, float))]
        positive = [a for a in amounts if a > 0]
        return {
            "column": key,
            "title": column.label,
            "total": round(sum(amounts), 2),
            "count": len(positive),
            "average": round(statistics.mean(positive), 2) if positive else 0,
            "median": round(statistics.median(positive), 2) if positive else 0,
            "dated_by": self._catalog.get(date_key).label if window is not None else None,
            "date_column": date_key if window is not None else None,
            "window_from": window[0].isoformat() if window and window[0] else None,
            "window_to": window[1].isoformat() if window and window[1] else None,
        }

    def _money_from_parts(self, cases, key, title, parts, windows) -> dict:
        """A total with no date of its own (GHL "Total Settlement Amount") while dates are filtered:
        add, per case, only the parts whose own date is in range. Case 2373 in Nov 2026 has a
        $25,000 settlement dated July and $75,000 UM dated November -> counts $75,000, not $100,000."""
        per_case = []
        for case in cases:
            amount = sum(
                float(case.values[p["column"]])
                for p in parts
                if windows[p["date"]] is not None
                and in_window(case.values.get(p["date"]), windows[p["date"]])
                and isinstance(case.values.get(p["column"]), (int, float))
            )
            if amount:
                per_case.append(amount)
        dated = [self._catalog.get(p["date"]).label for p in parts if windows[p["date"]] is not None]
        positive = [a for a in per_case if a > 0]
        return {
            "column": key,
            "title": title,
            "total": round(sum(per_case), 2),
            "count": len(positive),
            "average": round(statistics.mean(positive), 2) if positive else 0,
            "median": round(statistics.median(positive), 2) if positive else 0,
            "dated_by": " / ".join(dated),
            "combined_from": [self._catalog.get(p["column"]).label for p in parts if windows[p["date"]] is not None],
            "date_column": None,
            "window_from": None,
            "window_to": None,
        }

    def _date_split(self, cases: Sequence[Case], group_key: str, criteria: FilterCriteria) -> dict:
        """For a date-group filter: how many cases matched by each date, and by more than one."""
        group = self._catalog.date_group(group_key)
        members, start, end = criteria.group_ranges[group_key]
        # "Settlement Date" -> "Settlement", "UM Date" -> "UM" so the card reads "Settlement only / UM only / Both"
        labels = [re.sub(r"\s+Date$", "", self._catalog.get(k).label) for k in members]
        buckets: Counter = Counter()
        for case in cases:
            hits = tuple(k for k in members if in_window(case.values.get(k), (start, end)))
            if len(hits) == len(members):
                buckets["__all__"] += 1
            elif hits:
                buckets[hits[0] if len(hits) == 1 else "__some__"] += 1
        items = [
            {"label": f"{label} only", "count": buckets[k], "pct": _pct(buckets[k], len(cases)), "column": k}
            for k, label in zip(members, labels)
        ]
        if len(members) > 2 and buckets["__some__"]:
            items.append({"label": "Several", "count": buckets["__some__"], "pct": _pct(buckets["__some__"], len(cases)), "column": None})
        items.append({"label": "Both" if len(members) == 2 else "All", "count": buckets["__all__"],
                      "pct": _pct(buckets["__all__"], len(cases)), "column": None})
        return {
            "group": group.key,
            "title": f"{group.label}: which date matched",
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
            "items": items,
        }

    def _breakdown(self, cases: Sequence[Case], key: str, top: int) -> dict:
        column = self._catalog.get(key)
        counts = self._count(cases, key)
        blank = counts.pop(BLANK, 0)
        ranked = counts.most_common()
        items = [{"value": v, "label": v, "count": n, "pct": _pct(n, len(cases))} for v, n in ranked[:top]]
        rest = sum(n for _, n in ranked[top:])
        return {
            "column": key,
            "title": column.label,
            "items": items,
            "others": rest,
            "others_values": len(ranked) - len(items),
            "blank": blank,
            "filterable": column.filter == "multi",
        }

    # ── Data quality ────────────────────────────────────────────────────────
    def _quality(self, cases: Sequence[Case], snapshot: CaseSnapshot) -> list[dict]:
        checks = []
        loaded = [s for s in snapshot.firm_status.values() if s.ok]
        for key in self._spec.blank_checks:
            column = self._catalog.get(key)
            has_field = [s for s in loaded if key not in s.missing_columns]
            scoped = {s.firm_key for s in has_field}
            count = sum(1 for c in cases if c.firm_key in scoped and c.is_blank(key))
            params = {f"f.{key}": [BLANK]} if column.filter == "multi" else {f"{key}.has": ["no"]}
            if len(has_field) < len(loaded):
                params["f.firm"] = [s.firm_label for s in has_field]
            checks.append({
                "kind": "blank",
                "label": f"Missing {column.label}",
                "count": count,
                "params": params if column.filter else None,
                "missing_in": [s.firm_label for s in loaded if key in s.missing_columns],
            })

        issue_counts: Counter = Counter(issue for c in cases for issue in c.issues)
        for issue, count in sorted(issue_counts.items()):
            kind, _, key = issue.partition(":")
            column = self._catalog.get(key)
            if column is None:
                continue
            checks.append({
                "kind": kind,
                "label": f"{_ISSUE_LABELS.get(kind, kind.title())} {column.label}",
                "count": count,
                "params": {"issue": [issue]},
                "missing_in": [],
            })
        return checks

    # ── Helpers ─────────────────────────────────────────────────────────────
    def _count(self, cases: Iterable[Case], key: str) -> Counter:
        column = self._catalog.get(key)
        counts: Counter = Counter()
        for case in cases:
            counts.update(values_for_filter(case, column))
        return counts

    @staticmethod
    def _item(value: str, label: str, count: int, total: int, tone: Optional[str]) -> dict:
        return {"value": value, "label": label, "count": count, "pct": _pct(count, total), "tone": tone}


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0
