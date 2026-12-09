"""
controllers/settlement.py — The Settlement and Reductions tab (left menu).

The page renders as a shell; settlement_reductions.js loads the numbers from
/api/settlement-reductions, which reads the same cached case snapshot as Cases
Overview (no extra GHL/Clio calls) and takes the same filter params:
    year=2026   f.firm=DTL   f.case_manager=<name>   f.state=FL   (repeat f.* for several values)
"""

from __future__ import annotations

import dataclasses
import logging

from flask import Blueprint, current_app, jsonify, render_template, request
from flask_login import login_required

from services.container import container

log = logging.getLogger(__name__)
settlement_bp = Blueprint("settlement", __name__)


@settlement_bp.get("/settlement-reductions")
@login_required
def index():
    return render_template("settlement/index.html")


def _without(criteria, keys):
    return dataclasses.replace(criteria, multi={k: v for k, v in criteria.multi.items() if k not in keys})


@settlement_bp.get("/api/settlement-reductions")
@login_required
def data():
    c = container()
    service = c.settlement_reductions
    snapshot = c.cases.snapshot(force_refresh=request.args.get("refresh") == "1")
    criteria = c.filter_parser.parse(request.args)
    cases = c.case_filter.apply(snapshot.cases, criteria)
    try:
        asked_year = int(request.args.get("year") or 0) or None
    except ValueError:
        asked_year = None

    # The Year list and default year ignore the Case Manager / State picks, so they never jump.
    year_pool = c.case_filter.apply(snapshot.cases, _without(criteria, service.filter_columns))
    report = service.build(cases, asked_year, year_pool=year_pool)

    # Each list shows what's available given the OTHER filters (not itself), like a facet.
    filters = []
    for key in service.filter_columns:
        pool = c.case_filter.apply(snapshot.cases, _without(criteria, (key,)))
        facet = service.facet_options(pool, report["year"], key)
        facet["selected"] = sorted(criteria.multi.get(key, ()))
        filters.append(facet)

    return jsonify({
        "report": report,
        "filters": filters,
        "firms": [{"key": f.key, "label": f.label} for f in c.firms.all],
        "status": {
            "loaded_at": snapshot.loaded_at.isoformat(),
            "ttl_seconds": current_app.config["CACHE_TTL_SECONDS"],
            "refreshing": c.cases.is_refreshing,
            "firms": [s.to_dict() for s in snapshot.firm_status.values()],
        },
    })
