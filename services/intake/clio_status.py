"""
services/intake/clio_status.py — Where the Pipeline & Stage tab gets Clio statuses from.

The original script read them from Supabase; this dashboard reads GHL (and Clio
only for the legacy Clio firms), so the default provider returns nothing and the Clio
columns/filters stay hidden. To bring them back, write a provider that
implements statuses() and pass it in services/container.py — nothing else changes.
"""

from __future__ import annotations

from typing import Dict, Protocol, Tuple

# {firm key: {clio matter id: (client/file status, open/closed, matter stage)}}
ClioStatuses = Dict[str, Dict[str, Tuple[str, str, str]]]


class ClioStatusProvider(Protocol):
    def statuses(self) -> Tuple[ClioStatuses, str]:
        """-> (statuses, note). The note explains a blank result; '' if fine."""


class NullClioStatusProvider:
    def statuses(self) -> Tuple[ClioStatuses, str]:
        return {}, "Clio statuses aren't shown in this tab (it reads GHL only)."
