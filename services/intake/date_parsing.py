"""
services/intake/date_parsing.py — Date helpers for the intake reports.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Optional

_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_US_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def parse_received(value) -> Optional[date]:
    """'2026-09-08T00:00:00.000Z' (or 9/8/2026, or epoch millis) -> date.

    Read as a calendar date with no timezone shift: GHL stores date-only
    fields at midnight UTC, and converting to local time would move every
    lead back a day. (Same rule as generate_new_leads_report.py.)
    """
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    m = _ISO_DATE.match(s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = _US_DATE.match(s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    if s.isdigit() and len(s) >= 10:
        try:
            return datetime.fromtimestamp(int(s) / 1000.0, tz=timezone.utc).date()
        except (ValueError, OverflowError, OSError):
            return None
    return None


def parse_timestamp(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
