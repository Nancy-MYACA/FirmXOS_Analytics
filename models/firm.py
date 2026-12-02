"""
models/firm.py — GHL sub-accounts (firms) the dashboard reads from.

Firm metadata lives in mappings/firms.json; secrets come from the
environment (GHL_<PREFIX>_API_KEY / GHL_<PREFIX>_LOCATION_ID). The API key
is excluded from repr() so it never lands in a log line or traceback.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional


@dataclass(frozen=True)
class Firm:
    key: str
    label: str
    env_prefix: str
    case_tag: str
    location_id: str = ""
    api_key: str = field(default="", repr=False)
    field_overrides: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.location_id and self.case_tag)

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
        firms = []
        for raw in data.get("firms", []):
            prefix = raw["env_prefix"].upper()
            firms.append(
                Firm(
                    key=raw["key"],
                    label=raw["label"],
                    env_prefix=prefix,
                    case_tag=(environ.get(f"GHL_{prefix}_CASE_TAG") or raw.get("case_tag") or "").strip(),
                    location_id=(environ.get(f"GHL_{prefix}_LOCATION_ID") or "").strip(),
                    api_key=(environ.get(f"GHL_{prefix}_API_KEY") or "").strip(),
                    field_overrides={k: tuple(v) for k, v in (raw.get("field_overrides") or {}).items()},
                )
            )
        return cls(firms)

    @property
    def all(self) -> tuple[Firm, ...]:
        return self._firms

    @property
    def configured(self) -> tuple[Firm, ...]:
        return tuple(f for f in self._firms if f.is_configured)

    def get(self, key: str) -> Optional[Firm]:
        return self._by_key.get(key)
