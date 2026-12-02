"""
services/us_states.py — Turn free-text locations into a two-letter US state code.

Clio's "Client Location" is typed by hand ("Houston, Texas", "Miami FL 33101",
"tx", "Kentucky"), while GHL uses a state dropdown ("TX"). This makes both read
the same so the State filter and breakdowns work across firms.

Rules, in order: a two-letter code at the end ("Kansas City, MO" -> MO, even
though "Kansas" is a state); then a full state name anywhere ("Houston, Texas");
then any valid two-letter code as its own word. If
nothing matches, the cleaned text is kept as typed and flagged for review.
"""

from __future__ import annotations

import re
from typing import Optional, Tuple

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
    "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia", "PR": "Puerto Rico",
}
# Longest names first so "West Virginia" wins over "Virginia", "Arkansas" over "Kansas".
_NAMES = sorted(((name.upper(), code) for code, name in STATES.items()), key=lambda nc: -len(nc[0]))
_NAME_PATTERNS = [(re.compile(rf"\b{re.escape(name)}\b"), code) for name, code in _NAMES]
_EXTRA = {"WASHINGTON DC": "DC", "WASHINGTON D.C.": "DC", "D.C.": "DC"}
# "IN", "OR", "ME" are also English words; as two-letter words they still count, which is
# the right call for an address field ("Portland, OR").
_CODE_WORD = re.compile(r"\b([A-Z]{2})\b")


def to_state_code(text: Optional[str]) -> Tuple[Optional[str], bool]:
    """Returns (value, recognised). Blank -> (None, True)."""
    if text is None:
        return None, True
    cleaned = re.sub(r"\s+", " ", str(text)).strip()
    if not cleaned:
        return None, True
    upper = cleaned.upper()
    for alias, code in _EXTRA.items():
        if alias in upper:
            return code, True
    # A code at the end wins over a city name that looks like a state ("Kansas City, MO").
    tail = re.sub(r"[\s\d,.-]+$", "", upper)
    last = _CODE_WORD.findall(tail[-3:]) if tail else []
    if last and last[-1] in STATES:
        return last[-1], True
    for pattern, code in _NAME_PATTERNS:
        if pattern.search(upper):
            return code, True
    codes = [c for c in _CODE_WORD.findall(upper) if c in STATES]
    if codes:
        return codes[-1], True
    return cleaned, False
