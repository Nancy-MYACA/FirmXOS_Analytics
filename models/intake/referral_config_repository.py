"""
models/intake/referral_config_repository.py — Reads mappings/referral_source_aliases.json.

Same format as FirmXos Data Tracking/scripts/referral_source_aliases.json (identical
copy as of 2026-12-04). Re-read on every report build, so an edit to the aliases
shows up on the next refresh without a restart.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from models.intake.referral_config import DEFAULT_SOURCE_FIELD, ReferralConfig, SplitFirm

log = logging.getLogger(__name__)


class ReferralConfigRepository:
    def __init__(self, path: Path):
        self._path = path

    def load(self) -> ReferralConfig:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Could not read %s: %s", self._path.name, exc)
            return ReferralConfig(load_error="%s could not be read (%s) - referral sources "
                                             "are only upper/trim normalized." % (self._path.name, exc))

        aliases = {k.strip().upper(): v.strip()
                   for k, v in (data.get("aliases") or {}).items()}
        raw_map = data.get("source_field_by_account") or {}
        field_by_firm = {k: v for k, v in raw_map.items()
                         if not k.startswith("_") and isinstance(v, str)}
        splits = []
        for slug, spec in (data.get("split_out_firms") or {}).items():
            if slug.startswith("_") or not isinstance(spec, dict):
                continue
            sources = frozenset(str(x).strip().upper()
                                for x in spec.get("referral_sources") or [] if str(x).strip())
            parent = spec.get("from_account")
            if sources and parent:
                splits.append(SplitFirm(slug=slug, label=spec.get("label") or slug.upper(),
                                        from_firm=parent, sources=sources))
        return ReferralConfig(
            aliases=aliases,
            field_by_firm=field_by_firm,
            default_field=raw_map.get("_default") or DEFAULT_SOURCE_FIELD,
            curated_fields=frozenset(data.get("curated_fields") or []),
            split_firms=tuple(splits),
        )
