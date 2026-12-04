"""
models/intake/pipeline.py — GHL pipelines, stages and opportunities for the Pipeline & Stage tab.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class Stage:
    id: str
    name: str


@dataclass(frozen=True)
class Pipeline:
    id: str
    name: str
    stages: Tuple[Stage, ...]


@dataclass(frozen=True)
class Opportunity:
    id: str
    contact_id: Optional[str]
    pipeline_id: str
    stage_id: str
    status: str
    created_at: Optional[str]
    last_stage_change_at: Optional[str]
