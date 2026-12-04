"""
services/intake/report_tables.py — Count tables (rows, totals, an 'Other' tail) for New Leads.

Shapes counts into table view-models (rows, totals, an 'Other' tail).
The templates only loop over these; all arithmetic happens here.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence, Tuple


@dataclass(frozen=True)
class BarRow:
    label: str
    value: int
    share_pct: float
    width_pct: int


@dataclass(frozen=True)
class BarTable:
    unit_label: str
    rows: Tuple[BarRow, ...]
    total: int


@dataclass(frozen=True)
class MatrixRow:
    label: str
    cells: Tuple[int, ...]
    total: int
    muted: bool = False


@dataclass(frozen=True)
class MatrixTable:
    row_label: str
    column_labels: Tuple[str, ...]
    rows: Tuple[MatrixRow, ...]
    column_totals: Tuple[int, ...]
    grand_total: int


def build_bar_table(counts: Mapping, keys: Sequence, labels: Sequence[str],
                    unit_label: str) -> Optional[BarTable]:
    total = sum(counts.get(k, 0) for k in keys)
    if not total:
        return None
    peak = max(counts.get(k, 0) for k in keys) or 1
    rows = tuple(
        BarRow(label=str(lbl), value=counts.get(k, 0),
               share_pct=100.0 * counts.get(k, 0) / total,
               width_pct=int(round(100.0 * counts.get(k, 0) / peak)))
        for k, lbl in zip(keys, labels))
    return BarTable(unit_label, rows, total)


def build_matrix_table(agg_map: Mapping[str, Mapping], keys: Sequence,
                       labels: Sequence[str], row_label: str,
                       top_n: int) -> Optional[MatrixTable]:
    """Rows sorted by total (desc); the tail past top_n collapses into
    'Other (n values)'."""
    totals = {name: sum(row.values()) for name, row in agg_map.items()}
    if not totals:
        return None
    ordered = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    head, tail = ordered[:top_n], ordered[top_n:]

    def row_of(name, row, muted=False):
        return MatrixRow(name, tuple(row.get(k, 0) for k in keys), sum(row.values()), muted)

    rows = [row_of(name, agg_map[name]) for name, _ in head]
    if tail:
        merged = defaultdict(int)
        for name, _ in tail:
            for k, v in agg_map[name].items():
                merged[k] += v
        rows.append(row_of("Other (%d values)" % len(tail), merged, muted=True))

    col_totals = tuple(sum(row.get(k, 0) for row in agg_map.values()) for k in keys)
    return MatrixTable(row_label, tuple(labels), tuple(rows), col_totals,
                       sum(totals.values()))
