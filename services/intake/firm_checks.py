"""
services/intake/firm_checks.py — Configuration sanity checks shown at the top of each report.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable, List

from models.firm import Firm


def firm_config_warnings(firms: Iterable[Firm]) -> List[str]:
    firms = list(firms)
    warnings = []
    for f in firms:
        if not f.is_configured:
            warnings.append(f"{f.label} is skipped. {f.missing_settings_hint}.")

    by_location = defaultdict(list)
    for f in firms:
        if f.location_id:
            by_location[f.location_id].append(f.label)
    for labels in by_location.values():
        if len(labels) > 1:
            warnings.append(
                "%s point at the same GHL sub-account (same location ID), so they are "
                "showing the same contacts. Check their values in the environment."
                % " and ".join(labels))
    return warnings
