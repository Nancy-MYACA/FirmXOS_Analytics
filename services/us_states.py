"""
services/us_states.py — Turn free-text locations into a two-letter US state code.

Clio's "Client Location" is typed by hand ("Houston, Texas", "Miami FL 33101",
"tx", "Kentucky"), while GHL uses a state dropdown ("TX"). This makes both read
the same so the State filter and breakdowns work across firms.

Rules, in order: a two-letter code at the end ("Kansas City, MO" -> MO, even
though "Kansas" is a state); then a full state name anywhere ("Houston, Texas");
then a known city / county / region ("Miami", "S FLA: Miami-Dade…", "Dekalb County",
"Chicago" — Legacy DTL's Clio Location is mostly typed this way); then any valid
two-letter code as its own word. If nothing matches, the cleaned text is kept as
typed and flagged for review.

Street addresses are common in Legacy DTL ("NE 2 Ave & NE 40 St", "SW 21 Ct."), so a
two-letter word right after a number ("21 Ct") never counts as a state, and the
compass/street words NE and CT only count on their own or at the very end
("Hartford, CT").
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
# Places typed instead of a state. Word-boundary match, checked after real state names.
_PLACES = {
    "FL": ["MIAMI", "MIA", "HIALEAH", "BROWARD", "DADE", "FLA", "ORLANDO", "TAMPA", "DAVIE",
           "PEMBROKE PINES", "HOLLYWOOD", "LAUDERDALE", "LAUDERHILL", "SUNRISE", "HILLSBOROUGH",
           "LEHIGH ACRES", "MIRAMAR", "KISSIMMEE", "CORAL GABLES", "CORAL SPRINGS", "DORAL", "MARGATE",
           "JACKSONVILLE", "NAPLES", "HOMESTEAD", "KENDALL", "BOCA RATON", "PALM BEACH", "PLANTATION",
           "WESTON", "AVENTURA", "OPA LOCKA", "OPA-LOCKA", "SWEETWATER", "CUTLER BAY", "PALMETTO BAY",
           "BISCAYNE", "OCALA", "LAKELAND", "OSCEOLA", "POMPANO", "DEERFIELD", "TAMARAC", "CLEARWATER",
           "ST PETERSBURG", "ST. PETERSBURG", "FORT MYERS", "FT MYERS", "FT. MYERS", "CAPE CORAL",
           "SARASOTA", "TALLAHASSEE", "GAINESVILLE", "DAYTONA", "PALM BAY", "OKEECHOBEE", "KROME",
           "FLORIDA CITY", "NORTH MIAMI", "HALLANDALE", "DANIA"],
    "GA": ["DEKALB", "ATLANTA", "GWINNETT", "MARIETTA", "COBB COUNTY", "CLAYTON COUNTY"],
    "IL": ["CHICAGO", "CICERO", "JOLIET", "NAPERVILLE", "EVANSTON", "SCHAUMBURG", "WAUKEGAN", "ROCKFORD"],
    "TX": ["HOUSTON", "DALLAS", "SAN ANTONIO", "EL PASO", "FORT WORTH", "KATY"],
    "NY": ["BROOKLYN", "BRONX", "QUEENS", "MANHATTAN", "STATEN ISLAND"],
}
_PLACE_PATTERNS = sorted(
    ((re.compile(rf"(?<![A-Z]){re.escape(p)}(?![A-Z])"), code, len(p)) for code, ps in _PLACES.items() for p in ps),
    key=lambda t: -t[2],
)
_STREET_WORDS = frozenset({"NE", "CT"})   # "NE 2 Ave", "SW 21 Ct" — Nebraska/Connecticut only when alone
_AFTER_NUMBER = re.compile(r"\d\s*\.?\s*$")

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
    if last and last[-1] in STATES and not _street_code(tail, last[-1]):
        place = _place_code(upper) if last[-1] == "CO" else None   # "Osceola co" = county, not Colorado
        return (place or last[-1]), True
    for pattern, code in _NAME_PATTERNS:
        if pattern.search(upper):
            return code, True
    place = _place_code(upper)
    if place:
        return place, True
    codes = [c for c in _CODE_WORD.findall(upper)
             if c in STATES and (c not in _STREET_WORDS or upper.strip(" .,") == c)]
    if codes:
        return codes[-1], True
    return cleaned, False


def _place_code(upper: str) -> Optional[str]:
    for pattern, code, _ in _PLACE_PATTERNS:
        if pattern.search(upper):
            return code
    return None


def _street_code(tail: str, code: str) -> bool:
    """True when the code at the end is really part of a street address ("SW 21 Ct")."""
    before = tail[: tail.rfind(code)]
    return bool(_AFTER_NUMBER.search(before))
