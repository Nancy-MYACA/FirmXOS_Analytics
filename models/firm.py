"""
models/firm.py — The firms (data sources) the dashboard reads from.

Each firm lives in one system:
  * "ghl"  — a GHL sub-account. Secrets: GHL_<PREFIX>_API_KEY / GHL_<PREFIX>_LOCATION_ID.
  * "clio" — a Clio account with no GHL sub-account (Legacy Zentory, Legacy DTL). Secret: the
             environment variable named in `credential_env`, holding the token-broker
             link that hands out a short-lived Clio access token.

Firm metadata lives in mappings/firms.json; secrets only ever come from the
environment and are excluded from repr(), so they never land in a log line,
traceback or error message.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional

SOURCES = frozenset({"ghl", "clio"})
NORMALIZERS = frozenset({None, "us_state", "yes_no"})


@dataclass(frozen=True)
class ClioFieldSpec:
    """Where one dashboard column comes from in Clio.

    standard:  a built-in matter attribute path, e.g. "display_number", "client.name",
               "responsible_attorney.name", "open_date", "status", "location".
    custom:    custom field names to try (first one present wins); matching ignores case/spaces.
    normalize: optional clean-up — "us_state" turns "Houston, Texas" into "TX";
               "yes_no" turns a typed Hospital/EMS note into Yes / No.
    sum:       other column keys to add up instead (e.g. Total = Settlement + UM, for
               firms whose Clio has no total field).
    """

    standard: Optional[str] = None
    custom: tuple[str, ...] = ()
    normalize: Optional[str] = None
    sum: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, raw: dict) -> "ClioFieldSpec":
        custom = raw.get("custom") or ()
        normalize = raw.get("normalize")
        if normalize not in NORMALIZERS:
            raise ValueError(f"firms.json: unknown normalize {normalize!r}")
        return cls(
            standard=raw.get("standard"),
            custom=tuple([custom] if isinstance(custom, str) else custom),
            normalize=normalize,
            sum=tuple(raw.get("sum") or ()),
        )


@dataclass(frozen=True)
class Firm:
    key: str
    label: str
    env_prefix: str
    case_tag: str = ""
    location_id: str = ""
    api_key: str = field(default="", repr=False)
    field_overrides: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    source: str = "ghl"
    credential_env: str = ""
    clio_token_url: str = field(default="", repr=False)
    clio_fields: Mapping[str, ClioFieldSpec] = field(default_factory=dict)
    # Dropdown option id -> text for options Clio no longer lists (retired/deleted options that
    # old matters still hold). Clio's own list always wins; this only fills the gaps.
    clio_retired_options: Mapping[str, str] = field(default_factory=dict)

    @property
    def is_configured(self) -> bool:
        if self.source == "clio":
            return bool(self.clio_token_url)
        return bool(self.api_key and self.location_id and self.case_tag)

    @property
    def missing_settings_hint(self) -> str:
        if self.source == "clio":
            return f"Not configured — set {self.credential_env or 'the Clio credential'}"
        return f"Not configured — set GHL_{self.env_prefix}_API_KEY and GHL_{self.env_prefix}_LOCATION_ID"

    def field_names_for(self, column_key: str, default: tuple[str, ...]) -> tuple[str, ...]:
        """GHL field names to try for a column in this firm (override wins)."""
        return tuple(self.field_overrides.get(column_key) or default)


class FirmRegistry:
    """All firms from firms.json, with credentials resolved from the environment."""

    def __init__(self, firms: list[Firm]):
        self._firms = tuple(firms)
        self._by_key = {f.key: f for f in self._firms}

    @classmethod
    def from_file(cls, path: Path, environ: Optional[Mapping[str, str]] = None) -> "FirmRegistry":
        environ = os.environ if environ is None else environ
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return cls([cls._parse(raw, environ) for raw in data.get("firms", [])])

    @staticmethod
    def _parse(raw: dict, environ: Mapping[str, str]) -> Firm:
        source = raw.get("source", "ghl")
        if source not in SOURCES:
            raise ValueError(f"firms.json: firm {raw.get('key')!r} has unknown source {source!r}")
        prefix = raw.get("env_prefix", raw["key"]).upper()
        if source == "clio":
            credential_env = raw.get("credential_env") or ""
            return Firm(
                key=raw["key"],
                label=raw["label"],
                env_prefix=prefix,
                source="clio",
                credential_env=credential_env,
                clio_token_url=(environ.get(credential_env) or "").strip().strip('"').strip("'"),
                clio_fields={k: ClioFieldSpec.from_dict(v) for k, v in (raw.get("clio_fields") or {}).items()},
                clio_retired_options={str(k): str(v) for k, v in (raw.get("clio_retired_options") or {}).items()
                                      if not str(k).startswith("_")},
            )
        return Firm(
            key=raw["key"],
            label=raw["label"],
            env_prefix=prefix,
            case_tag=(environ.get(f"GHL_{prefix}_CASE_TAG") or raw.get("case_tag") or "").strip(),
            location_id=(environ.get(f"GHL_{prefix}_LOCATION_ID") or "").strip(),
            api_key=(environ.get(f"GHL_{prefix}_API_KEY") or "").strip(),
            field_overrides={k: tuple(v) for k, v in (raw.get("field_overrides") or {}).items()},
        )

    @property
    def all(self) -> tuple[Firm, ...]:
        return self._firms

    @property
    def configured(self) -> tuple[Firm, ...]:
        return tuple(f for f in self._firms if f.is_configured)

    def get(self, key: str) -> Optional[Firm]:
        return self._by_key.get(key)
