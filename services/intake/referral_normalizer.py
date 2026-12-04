"""
services/intake/referral_normalizer.py — Referral-source and accident-state cleanup.

Ported unchanged from FirmXos Data Tracking/scripts/generate_new_leads_report.py
so both reports roll sources up identically.
"""
from __future__ import annotations

import difflib
import re
from typing import Iterable, List, Mapping, Optional, Tuple

BLANK = "(not set)"
UNKNOWN = "UNKNOWN"

US_STATES = frozenset({
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI",
    "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN",
    "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
    "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA",
    "WV", "WI", "WY", "PR",
})

JUNK_RE = re.compile(
    r"^(LOREM|IPSUM|DOLOR|ELIT |EUM ET|IN EXCEPTURI|AT IPSAM|SIT AMET|"
    r"CONSECTETUR|TEST|ASDF|QWERTY|N/?A)\b|^(ELIT TEMPOR LABORIS|"
    r"EUM ET INCIDIDUNT EN|IN EXCEPTURI COMMODO|AT IPSAM QUI ERROR E)$"
)
# "DTL/ELITE" -> "ELITE". A hyphen only counts as a separator for the firm
# initialisms people actually type that way ("DTL -SHEILA"), never for CW.
FIRM_PREFIX_RE = re.compile(
    r"^(?:(?:DTL|VED|ZEN|ZENA|ZENTORY|CW|CWI)\s*/\s*"
    r"|(?:DTL|VED|ZEN)\s*-\s*)"
)
STATE_SUFFIX_RE = re.compile(r"[\s\-]+([A-Z]{2})$")


class ReferralNormalizer:
    def __init__(self, aliases: Mapping[str, str]):
        self._aliases = aliases

    @property
    def alias_targets(self) -> set:
        return set(self._aliases.values())

    def clean(self, raw, curated: bool = False) -> str:
        """GHL referral text -> canonical source name.

        curated=True: the value is from a field the firm maintains by hand
        (DTL's Referral Source - Converted), so only case/whitespace + alias
        lookup apply -- labels like 'DTL/INJURY 360' are kept intact.
        """
        if raw is None:
            return BLANK
        s = re.sub(r"\s+", " ", str(raw)).strip().upper()
        if not s:
            return BLANK
        if JUNK_RE.match(s):
            return UNKNOWN
        if curated:
            return self._aliases.get(s, s)

        for _ in range(3):                       # DTL/BOURBON/AURA -> BOURBON/AURA
            new = FIRM_PREFIX_RE.sub("", s).strip()
            if new == s or not new:
                break
            s = new
        if not s:
            return BLANK

        m = STATE_SUFFIX_RE.search(s)            # never reduce the name to nothing
        if m and m.group(1) in US_STATES:
            stripped = s[: m.start()].strip()
            if len(stripped) >= 2:
                s = stripped
        return self._aliases.get(s, s)

    def probable_variants(self, source_counts: Mapping[str, int]) -> List[Tuple[str, int, str]]:
        """Names that look like a misspelling of a much bigger, established one."""
        targets = self.alias_targets
        known = targets | {s for s, n in source_counts.items() if n >= 20}
        known.discard(BLANK)
        known.discard(UNKNOWN)
        out = []
        for name, n in sorted(source_counts.items(), key=lambda kv: -kv[1]):
            if name in (BLANK, UNKNOWN) or name in targets:
                continue
            best, best_score = None, 0.0
            for cand in known:
                if cand == name or source_counts.get(cand, 0) < max(n * 3, 10):
                    continue
                score = difflib.SequenceMatcher(None, name, cand).ratio()
                if score > best_score:
                    best, best_score = cand, score
            if best and best_score >= 0.82:
                out.append((name, n, best))
        return out


def clean_state(accident_state: Optional[str], contact_state: Optional[str]) -> str:
    """Accident state, falling back to the contact's address state."""
    for v in (accident_state, contact_state):
        if v is None:
            continue
        s = str(v).strip().upper()
        if not s:
            continue
        if s in US_STATES or len(s) == 2:
            return s
    return BLANK
