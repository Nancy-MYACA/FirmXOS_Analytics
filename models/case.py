"""
models/case.py — Domain objects: one Case per GHL contact that counts as a case,
plus the snapshot that holds every firm's cases after a load.

Values are stored already typed (date, float, str, tuple[StageRef]) so the
filter/sort/summary code never re-parses GHL strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class StageRef:
    """A contact's position in one GHL pipeline."""

    pipeline: str
    stage: str
    status: str = "open"  # open | won | lost | abandoned

    @property
    def display(self) -> str:
        if self.status and self.status != "open":
            return f"{self.stage} ({self.status})"
        return self.stage


@dataclass
class Case:
    id: str                       # GHL contact id, or Clio matter id
    firm_key: str
    firm_label: str
    location_id: str
    values: dict[str, Any] = field(default_factory=dict)
    issues: set[str] = field(default_factory=set)   # data-quality flags, e.g. "invalid:accident_date"
    source: str = "ghl"                              # "ghl" contact or "clio" matter

    def get(self, key: str) -> Any:
        return self.values.get(key)

    def is_blank(self, key: str) -> bool:
        value = self.values.get(key)
        return value is None or value == "" or value == ()


@dataclass(frozen=True)
class FirmLoadStatus:
    firm_key: str
    firm_label: str
    ok: bool
    configured: bool
    case_count: int = 0
    seconds: float = 0.0
    error: Optional[str] = None
    complete: bool = True
    missing_columns: tuple[str, ...] = ()   # columns whose GHL field doesn't exist in this firm

    def to_dict(self) -> dict:
        return {
            "firm": self.firm_key,
            "label": self.firm_label,
            "ok": self.ok,
            "configured": self.configured,
            "cases": self.case_count,
            "seconds": round(self.seconds, 1),
            "error": self.error,
            "complete": self.complete,
            "missing_columns": list(self.missing_columns),
        }


@dataclass(frozen=True)
class CaseSnapshot:
    cases: tuple[Case, ...]
    loaded_at: datetime
    firm_status: Mapping[str, FirmLoadStatus]

    def find(self, firm_key: str, contact_id: str) -> Optional[Case]:
        for case in self.cases:
            if case.id == contact_id and case.firm_key == firm_key:
                return case
        return None

    def firms_missing(self, column_key: str) -> list[str]:
        """Labels of loaded firms where this column has no GHL field."""
        return [s.firm_label for s in self.firm_status.values() if s.ok and column_key in s.missing_columns]
