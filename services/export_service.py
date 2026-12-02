"""
services/export_service.py — Download the filtered client list with every field.

Exporters share one interface (format_key, mimetype, extension, render) and
are looked up from a registry, so adding e.g. a PDF export is a new class,
not an edit to the controller.

Both formats include every column from columns.json (all sections), plus
where the record lives (GHL or Clio), its id and a link to it. Cells that
start with = + - @ are neutralised so a value typed into GHL or Clio can
never run as a spreadsheet formula.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import Protocol, Sequence

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill

from models.case import Case
from models.column import ColumnCatalog, ColumnDef
from services.presenter import SOURCE_LABELS, CasePresenter, format_value

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_text(text: str) -> str:
    return "'" + text if text and text.startswith(_FORMULA_PREFIXES) else text


class Exporter(Protocol):
    format_key: str
    mimetype: str
    extension: str

    def render(self, cases: Sequence[Case]) -> bytes: ...


class _BaseExporter:
    def __init__(self, catalog: ColumnCatalog, presenter: CasePresenter):
        self._catalog = catalog
        self._presenter = presenter

    @property
    def _columns(self) -> tuple[ColumnDef, ...]:
        return self._catalog.columns

    def _headers(self) -> list[str]:
        return [c.export_label for c in self._columns] + ["Source", "Record ID (GHL contact / Clio matter)", "Record Link"]


class CsvExporter(_BaseExporter):
    format_key = "csv"
    mimetype = "text/csv"
    extension = "csv"

    def render(self, cases: Sequence[Case]) -> bytes:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(self._headers())
        for case in cases:
            row = [safe_text(format_value(c, case.values.get(c.key))) for c in self._columns]
            writer.writerow(row + [SOURCE_LABELS.get(case.source, case.source), case.id, self._presenter.record_url(case)])
        # UTF-8 BOM so Excel opens accented names (Piñero) correctly.
        return ("﻿" + buffer.getvalue()).encode("utf-8")


class XlsxExporter(_BaseExporter):
    format_key = "xlsx"
    mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    extension = "xlsx"

    _SECTION_FILL = PatternFill("solid", fgColor="DB0808")
    _HEADER_FILL = PatternFill("solid", fgColor="1F1F1F")
    _WHITE_BOLD = Font(bold=True, color="FFFFFF")
    _NUMBER_FORMATS = {"date": "mm/dd/yyyy", "money": '"$"#,##0.00', "number": "#,##0"}

    def render(self, cases: Sequence[Case]) -> bytes:
        wb = Workbook(write_only=True)
        ws = wb.create_sheet("Clients")
        ws.freeze_panes = "D3"   # keep section + field headers and Firm / Client / Matter # visible
        widths = {"longtext": 50, "pipeline": 34, "date": 13, "money": 15, "number": 10}
        for idx, column in enumerate(self._columns, start=1):
            ws.column_dimensions[_col_letter(idx)].width = widths.get(column.type, 22)

        ws.append(self._section_row(ws))
        ws.append([self._header_cell(ws, h, self._HEADER_FILL) for h in self._headers()])
        for case in cases:
            row = [self._value_cell(ws, c, case.values.get(c.key)) for c in self._columns]
            row += [SOURCE_LABELS.get(case.source, case.source), case.id, self._presenter.record_url(case)]
            ws.append(row)
        ws.auto_filter.ref = f"A2:{_col_letter(len(self._headers()))}{len(cases) + 2}"

        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    def _section_row(self, ws) -> list:
        row, previous = [], None
        for column in self._columns:
            label = column.section_label if column.section_key != previous else ""
            previous = column.section_key
            row.append(self._header_cell(ws, label, self._SECTION_FILL))
        return row + [self._header_cell(ws, "Record", self._SECTION_FILL)] + [
            self._header_cell(ws, "", self._SECTION_FILL) for _ in range(2)]

    def _header_cell(self, ws, text: str, fill: PatternFill) -> WriteOnlyCell:
        cell = WriteOnlyCell(ws, value=text)
        cell.font, cell.fill = self._WHITE_BOLD, fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        return cell

    def _value_cell(self, ws, column: ColumnDef, value) -> WriteOnlyCell:
        if isinstance(value, date) or (column.type in ("money", "number") and isinstance(value, (int, float))):
            cell = WriteOnlyCell(ws, value=value)
            cell.number_format = self._NUMBER_FORMATS.get(column.type, "General")
            return cell
        text = format_value(column, value)
        cell = WriteOnlyCell(ws, value=text)
        cell.data_type = "s"   # never let openpyxl treat "=..." as a formula
        return cell


def _col_letter(index: int) -> str:
    letters = ""
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


class ExportService:
    def __init__(self, exporters: Sequence[Exporter]):
        self._exporters = {e.format_key: e for e in exporters}

    @property
    def formats(self) -> tuple[str, ...]:
        return tuple(self._exporters)

    def get(self, format_key: str) -> Exporter | None:
        return self._exporters.get(format_key)
