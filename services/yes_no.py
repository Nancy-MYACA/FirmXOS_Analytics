"""
services/yes_no.py — Turn a free-text Hospital / EMS note into Yes / No.

Legacy DTL's Clio "Hospital/DOS" and "EMS" fields are typed by hand ("No", "N/A",
"Mercy Hospital", "Yes - not transported", "EMS NO - HOSPITAL NO"). Nancy's rule
(Mapping.xlsx, 2026-12-10): a real name or a yes -> "Yes"; no / none / n/a -> "No".

Values that are neither ("Pending", "TBD", "Unk") are not guessed: they show as
"Pending" or "Unknown" so nobody reads them as a No.
"""

from __future__ import annotations

import re
from typing import Optional, Tuple

_YES = re.compile(r"^(yes|y)\b")
_PENDING = re.compile(r"^(pending|tbd|tba|still pending|waiting)\b")
_UNKNOWN = re.compile(r"^(unk|uk|unknown|not sure|ask|\?+)$")
_NO = re.compile(r"(^|[^a-z])(no+|nono|nop|nope|none|n\s*/+\s*a|na|0)([^a-z]|$)"
                 r"|^not (seen|deployed|called|applicable)\b")


def to_yes_no(text) -> Tuple[Optional[str], bool]:
    """Returns (value, recognised). Blank -> (None, True)."""
    if text is None:
        return None, True
    cleaned = re.sub(r"\s+", " ", str(text)).strip().lower().rstrip(".!,;:-")
    if not cleaned:
        return None, True
    if _YES.search(cleaned):
        return "Yes", True
    if _PENDING.match(cleaned):
        return "Pending", True
    if _UNKNOWN.match(cleaned):
        return "Unknown", True
    if _NO.search(cleaned):
        return "No", True
    return "Yes", True        # a hospital / rescue name means they went
