"""
services/settlement_export.py — Excel / CSV download of the Settlement & Reductions case list.

Exports exactly the rows the tab shows: the year + filters, optionally narrowed to one
clicked number (a "selection": month, reduction state, completion month, status).
The KPI cards at the top use `once`: one row per case (a case settled in two months
is merged into one row with both amounts), so the list matches the card's count.
Text cells are neutralised like the main export, so a value typed into GHL or Clio can
never run as a spreadsheet formula.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional, Sequence

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill

from services.export_service import ID_HEADERS, record_ids, safe_text
from services.settlement_reduction_service import EARLIER, month_label

STATE_LABELS = {"dated": "Reduction complete", "undated": "Complete, date not recorded", "pending": "Reduction pending"}
# Selection-only group: both kinds of complete (the "Reduction complete" card).
RSTATE_GROUPS = {"complete": ("dated", "undated")}
_RSTATE_TEXT = {**{k: v.lower() for k, v in STATE_LABELS.items()}, "complete": "reduction complete (with or without a date)"}


@dataclass(frozen=True)
class Selection:
    """One clicked number on the tab. Empty = every settled case in the year."""
    month: str = ""
    rstate: str = ""
    complete_month: str = ""
    status: str = ""
    once: bool = False          # one row per case (KPI cards)

    @classmethod
    def from_args(cls, args) -> "Selection":
        def get(key: str, limit: int = 200) -> str:
            return (args.get(f"sel.{key}") or "").strip()[:limit]
        rstate = get("rstate")
        return cls(month=get("month", 7), rstate=rstate if rstate in _RSTATE_TEXT else "",
                   complete_month=get("complete_month", 7), status=get("status"), once=get("once") == "1")

    def matches(self, row: Mapping) -> bool:
        return ((not self.month or row["month"] == self.month)
                and (not self.rstate or row["state"] in RSTATE_GROUPS.get(self.rstate, (self.rstate,)))
                and (not self.complete_month or row["complete_month"] == self.complete_month)
                and (not self.status or (row["status"] or "(Blank)") == self.status))

    def describe(self) -> str:
        parts = []
        if self.month:
            parts.append(f"settled in {_month_text(self.month)}")
        if self.rstate:
            parts.append(_RSTATE_TEXT[self.rstate])
        if self.complete_month:
            parts.append(f"reductions completed in {_month_text(self.complete_month)}")
        if self.status:
            parts.append(f"status {self.status}")
        text = ", ".join(parts) or "all settled cases"
        return text + (" (one row per case)" if self.once else "")

    def apply(self, rows: Sequence[Mapping]) -> list[dict]:
        picked = [r for r in rows if self.matches(r)]
        return merge_per_case(picked) if self.once else [dict(r) for r in picked]


def merge_per_case(rows: Sequence[Mapping]) -> list[dict]:
    """One row per case: amounts and parts added up, dated by its first settlement.
    Same rule as the year totals on the KPI cards."""
    merged: dict[tuple, dict] = {}
    for row in rows:
        key = (row["firm"], row["id"])
        if key not in merged:
            merged[key] = {**row, "parts": dict(row.get("parts") or {})}
            continue
        m = merged[key]
        if row["settled_on"] < m["settled_on"]:
            m.update(month=row["month"], settled_on=row["settled_on"], complete_month=row["complete_month"])
        m["amount"] = round(m["amount"] + row["amount"], 2)
        for k, v in (row.get("parts") or {}).items():
            m["parts"][k] = round(m["parts"].get(k, 0) + v, 2)
    return list(merged.values())


def _month_text(key: str) -> str:
    if key == EARLIER:
        return "an earlier year"
    try:
        return month_label(key)
    except (ValueError, IndexError):
        return key


HEADERS = ["Firm", "Client", "Matter #", *ID_HEADERS, "Settled In", "Settled On", "Settlement", "UM", "Settled Amount",
           "Reduction Status", "Reduction Complete Date", "Completed In", "Days to Complete",
           "Client / File Status", "Case Manager", "Accident State", "Reduction Specialist", "Record Link"]
_KINDS = ["text", "text", "text", "id", "id", "text", "date", "money", "money", "money",
          "text", "date", "text", "number", "text", "text", "text", "text", "text"]
_WIDTHS = [10, 26, 12, 24, 14, 11, 12, 13, 12, 14, 26, 14, 12, 10, 40, 22, 9, 22, 50]


def _iso(value: Optional[str]) -> Optional[date]:
    return date.fromisoformat(value) if value else None


def row_values(row: Mapping) -> list:
    settled_on, completed_on = _iso(row["settled_on"]), _iso(row["completed_on"])
    days = (completed_on - settled_on).days if settled_on and completed_on and completed_on >= settled_on else None
    parts = row.get("parts") or {}
    return [
        row["firm"], row["name"], row["matter"], *record_ids(row.get("source", "ghl"), row.get("id")),
        _month_text(row["month"]), settled_on,
        parts.get("Settlement") or None, parts.get("UM") or None, row["amount"],
        STATE_LABELS.get(row["state"], row["state"]), completed_on,
        _month_text(row["complete_month"]) if row["complete_month"] else "", days,
        row["status"], row["case_manager"], row["accident_state"], row["specialist"], row["url"],
    ]


class SettlementExporter:
    formats = {
        "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
        "csv": ("text/csv", "csv"),
    }

    def render(self, fmt: str, rows: Sequence[Mapping], info: Sequence[tuple[str, str]]) -> bytes:
        return self._xlsx(rows, info) if fmt == "xlsx" else self._csv(rows)

    @staticmethod
    def _csv(rows: Sequence[Mapping]) -> bytes:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(HEADERS)
        for row in rows:
            values = row_values(row)
            writer.writerow([v.strftime("%m/%d/%Y") if isinstance(v, date) else
                             safe_text(v) if isinstance(v, str) else ("" if v is None else v) for v in values])
        return ("﻿" + buffer.getvalue()).encode("utf-8")   # BOM: Excel reads accents correctly

    @staticmethod
    def _xlsx(rows: Sequence[Mapping], info: Sequence[tuple[str, str]]) -> bytes:
        header_fill, title_fill = PatternFill("solid", fgColor="1F1F1F"), PatternFill("solid", fgColor="DB0808")
        white_bold = Font(bold=True, color="FFFFFF")
        formats = {"date": "mm/dd/yyyy", "money": '"$"#,##0.00', "number": "#,##0", "id": "0"}
        wb = Workbook(write_only=True)

        ws = wb.create_sheet("Cases")
        ws.freeze_panes = "C2"
        for i, width in enumerate(_WIDTHS):
            ws.column_dimensions[chr(65 + i)].width = width
        header = []
        for text in HEADERS:
            cell = WriteOnlyCell(ws, value=text)
            cell.font, cell.fill = white_bold, header_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            header.append(cell)
        ws.append(header)
        for row in rows:
            out = []
            for kind, value in zip(_KINDS, row_values(row)):
                cell = WriteOnlyCell(ws, value=value)
                if kind in formats and value is not None and not isinstance(value, str):
                    cell.number_format = formats[kind]
                elif isinstance(value, str):
                    cell.data_type = "s"   # never a formula
                out.append(cell)
            ws.append(out)
        total = WriteOnlyCell(ws, value=f"Total ({len(rows)} rows)")
        total.font = Font(bold=True)
        amount = WriteOnlyCell(ws, value=round(sum(r["amount"] for r in rows), 2))
        amount.number_format, amount.font = formats["money"], Font(bold=True)
        ws.append([total] + [None] * (HEADERS.index("Settled Amount") - 1) + [amount])
        ws.auto_filter.ref = f"A1:{chr(64 + len(HEADERS))}{len(rows) + 1}"

        about = wb.create_sheet("About this export")
        about.column_dimensions["A"].width = 22
        about.column_dimensions["B"].width = 90
        title = WriteOnlyCell(about, value="FirmXOS — Settlement & Reductions")
        title.font, title.fill = white_bold, title_fill
        about.append([title])
        for key, value in info:
            cell = WriteOnlyCell(about, value=value)
            cell.data_type = "s"
            about.append([key, cell])

        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
