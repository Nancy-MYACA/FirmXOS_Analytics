"""
services/value_parsers.py — Turn raw GHL values into typed, clean values.

One parser per column type, registered in PARSERS (add a type by adding a
class — nothing else changes). Each parser returns ParsedValue(value, issue):
`issue` is a short data-quality code when the raw value was present but
unusable (e.g. an accident date in year 0026), so the dashboard can count
those instead of silently dropping them.

Data quirks handled (found while profiling the live GHL data, Nov 2026):
  * DATE fields arrive as "2026-01-26T00:00:00.000Z" — the date part is the
    real calendar date; converting time zones would shift it by a day.
  * "Last Visit" is free text in ~15 formats (03/19/2026, 1/8/26, 12-04-2025,
    2026/02/04, 03.19.26 …).
  * Typos produce impossible years (0026, 1111, 0226) → flagged as invalid.
  * Text has stray spaces (" Luis Franco") → trimmed / collapsed.
  * Total Visit has phone numbers typed into it (8,779,557,778) → flagged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional, Protocol

MIN_VALID_YEAR = 1990
MAX_FUTURE_YEARS = 3

_WS = re.compile(r"\s+")
_FREE_DATE_FORMATS = (
    "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%m-%d-%y", "%m.%d.%Y", "%m.%d.%y",
    "%Y/%m/%d", "%Y-%m-%d", "%b %d %Y", "%B %d %Y", "%b %d, %Y", "%B %d, %Y",
)


@dataclass(frozen=True)
class ParsedValue:
    value: Any
    issue: Optional[str] = None


class ValueParser(Protocol):
    def parse(self, raw: Any) -> ParsedValue: ...


def clean_text(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, (list, tuple)):
        raw = ", ".join(str(x) for x in raw if x not in (None, ""))
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)  # NUMERICAL ids like Case Number CRM: 3674.0 -> "3674"
    return _WS.sub(" ", str(raw)).strip()


class TextParser:
    def parse(self, raw: Any) -> ParsedValue:
        text = clean_text(raw)
        return ParsedValue(text or None)


class LongTextParser:
    """Keeps line breaks (notes), trims each line."""

    def parse(self, raw: Any) -> ParsedValue:
        if raw is None:
            return ParsedValue(None)
        lines = [_WS.sub(" ", line).strip() for line in str(raw).splitlines()]
        text = "\n".join(line for line in lines if line)
        return ParsedValue(text or None)


class NumberParser:
    def __init__(self, max_plausible: Optional[float] = None):
        self._max = max_plausible

    def parse(self, raw: Any) -> ParsedValue:
        if raw is None or raw == "":
            return ParsedValue(None)
        if isinstance(raw, bool):
            return ParsedValue(None, "invalid")
        if isinstance(raw, (int, float)):
            number = float(raw)
        else:
            cleaned = re.sub(r"[,$\s]", "", str(raw))
            try:
                number = float(cleaned)
            except ValueError:
                return ParsedValue(None, "invalid")
        if number < 0 or (self._max is not None and number > self._max):
            return ParsedValue(None, "implausible")
        return ParsedValue(number)


class MoneyParser(NumberParser):
    def __init__(self):
        super().__init__(max_plausible=None)


class DateParser:
    def __init__(self, today: Optional[date] = None):
        self._today = today

    def _in_range(self, d: date) -> bool:
        today = self._today or date.today()
        return MIN_VALID_YEAR <= d.year <= today.year + MAX_FUTURE_YEARS

    def parse(self, raw: Any) -> ParsedValue:
        if raw is None or raw == "":
            return ParsedValue(None)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            # epoch milliseconds (GHL uses these for some standard fields)
            try:
                d = datetime.fromtimestamp(raw / 1000, tz=timezone.utc).date()
            except (OverflowError, OSError, ValueError):
                return ParsedValue(None, "invalid")
            return ParsedValue(d) if self._in_range(d) else ParsedValue(None, "invalid")

        text = clean_text(raw)
        d = self._parse_text(text)
        if d is None:
            return ParsedValue(None, "invalid")
        if not self._in_range(d):
            return ParsedValue(None, "invalid")
        return ParsedValue(d)

    @staticmethod
    def _parse_text(text: str) -> Optional[date]:
        # ISO dates: "2026-01-26", or GHL's "<year>-MM-DDT..." where a typo year such as
        # "0026-04-13T..." keeps its bad year (and is flagged) instead of being re-read.
        # "12-17-25" (no T, short first part) falls through to month-day-year below.
        iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?$", text) or \
            re.match(r"^(\d{1,4})-(\d{1,2})-(\d{1,2})[T ].*$", text)
        if iso:
            try:
                return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
            except ValueError:
                return None
        for fmt in _FREE_DATE_FORMATS:
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        # US month-first is the default; a first number above 12 can only be a day
        # ("25/06/2026"), so that one unambiguous case is read day-first.
        dmy = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})$", text)
        if dmy and int(dmy.group(1)) > 12:
            year = int(dmy.group(3))
            year += 2000 if year < 100 else 0
            try:
                return date(year, int(dmy.group(2)), int(dmy.group(1)))
            except ValueError:
                return None
        return None


# Column type -> parser factory. Category values are single-line text; the
# pipeline type is built by the mapper from opportunities, not parsed.
_PARSER_FACTORIES = {
    "text": lambda col: TextParser(),
    "category": lambda col: TextParser(),
    "longtext": lambda col: LongTextParser(),
    "number": lambda col: NumberParser(max_plausible=col.max_value),
    "money": lambda col: MoneyParser(),
    "date": lambda col: DateParser(),
}


def parser_for(column) -> ValueParser:
    """Parser for a ColumnDef (uses column.max_value for number sanity caps)."""
    try:
        return _PARSER_FACTORIES[column.type](column)
    except KeyError as exc:
        raise ValueError(f"No parser for column type {column.type!r}") from exc
