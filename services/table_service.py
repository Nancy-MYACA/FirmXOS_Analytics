"""
services/table_service.py — Sort and paginate the (already filtered) client list.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Sequence

from models.case import Case
from models.column import ColumnCatalog, ColumnDef
from services.presenter import CasePresenter, format_value


@dataclass(frozen=True)
class TableQuery:
    sort_key: str = "case_received_date"
    descending: bool = True
    page: int = 1
    page_size: int = 50

    @classmethod
    def from_args(cls, args, catalog: ColumnCatalog, allowed_sizes: Sequence[int], default_size: int) -> "TableQuery":
        sort_key = args.get("sort") or cls.sort_key
        if not catalog.has(sort_key):
            sort_key = cls.sort_key
        try:
            page = max(1, int(args.get("page", 1)))
        except ValueError:
            page = 1
        try:
            size = int(args.get("page_size", default_size))
        except ValueError:
            size = default_size
        if size not in allowed_sizes:
            size = default_size
        return cls(sort_key=sort_key, descending=(args.get("dir", "desc") != "asc"), page=page, page_size=size)


_CHUNKS = re.compile(r"(\d+)")


def natural_key(text: str) -> tuple:
    """Sort text the way people read it: "32" < "253" < "1001", "Case 9" < "Case 10".
    Digit runs compare as numbers; everything else case-insensitively."""
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in _CHUNKS.split(text.casefold()) if part)


def sort_key_for(column: ColumnDef, value: Any) -> Any:
    if isinstance(value, date):
        return (value.toordinal(),)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (float(value),)
    return natural_key(format_value(column, value))


class TableService:
    def __init__(self, catalog: ColumnCatalog, presenter: CasePresenter):
        self._catalog = catalog
        self._presenter = presenter

    def sort(self, cases: Sequence[Case], query: TableQuery) -> list[Case]:
        column = self._catalog.get(query.sort_key)
        filled = [c for c in cases if not c.is_blank(column.key)]
        blank = [c for c in cases if c.is_blank(column.key)]
        filled.sort(key=lambda c: sort_key_for(column, c.values.get(column.key)), reverse=query.descending)
        return filled + blank   # blanks always last, whichever direction

    def page(self, cases: Sequence[Case], query: TableQuery) -> dict:
        ordered = self.sort(cases, query)
        total = len(ordered)
        pages = max(1, math.ceil(total / query.page_size))
        page = min(query.page, pages)
        start = (page - 1) * query.page_size
        return {
            "rows": [self._presenter.row(c) for c in ordered[start:start + query.page_size]],
            "total": total,
            "page": page,
            "pages": pages,
            "page_size": query.page_size,
            "sort": query.sort_key,
            "dir": "desc" if query.descending else "asc",
        }
