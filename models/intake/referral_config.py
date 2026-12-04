"""
models/intake/referral_config.py — Referral-source rollups (mappings/referral_source_aliases.json).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Tuple

DEFAULT_SOURCE_FIELD = "referral_source"


@dataclass(frozen=True)
class SplitFirm:
    """A referral source reported as a firm of its own even though its contacts
    live in another firm's sub-account (e.g. LAMBO inside DTL)."""

    slug: str
    label: str
    from_firm: str
    sources: frozenset


@dataclass(frozen=True)
class ReferralConfig:
    aliases: Mapping[str, str] = field(default_factory=dict)
    field_by_firm: Mapping[str, str] = field(default_factory=dict)
    default_field: str = DEFAULT_SOURCE_FIELD
    curated_fields: frozenset = frozenset()
    split_firms: Tuple[SplitFirm, ...] = ()
    load_error: str = ""

    def field_for(self, firm_slug: str) -> str:
        return self.field_by_firm.get(firm_slug, self.default_field)
