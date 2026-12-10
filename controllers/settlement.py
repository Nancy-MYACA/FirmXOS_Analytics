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
from datetime import datetime

from flask import Blueprint, Response, abort, current_app, jsonify, render_template, request
from flask_login import login_required

from services.container import container
from services.settlement_export import STATE_LABELS, Selection, SettlementExporter

log = logging.getLogger(__name__)
settlement_bp = Blueprint("settlement", __name__)


@settlement_bp.get("/settlement-reductions")
@login_required
def index():
    return render_template("settlement/index.html")


def _without(criteria, keys):
    return dataclasses.replace(criteria, multi={k: v for k, v in criteria.multi.items() if k not in keys})


def _asked_year():
    try:
        return int(request.args.get("year") or 0) or None
    except ValueError:
        return None


def _report(snapshot, criteria):
    """The tab's numbers for the request's year + filters. The Year list and default year
    ignore the Case Manager / State picks, so picking one never moves the year."""
    c = container()
    service = c.settlement_reductions
    cases = c.case_filter.apply(snapshot.cases, criteria)
    year_pool = c.case_filter.apply(snapshot.cases, _without(criteria, service.filter_columns))
    return service.build(cases, _asked_year(), year_pool=year_pool)


@settlement_bp.get("/api/settlement-reductions")
@login_required
def data():
    c = container()
    service = c.settlement_reductions
    snapshot = c.cases.snapshot(force_refresh=request.args.get("refresh") == "1")
    criteria = c.filter_parser.parse(request.args)
    report = _report(snapshot, criteria)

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


@settlement_bp.get("/export/settlement-reductions/<fmt>")
@login_required
def export(fmt: str):
    """The case list behind the tab (or behind one clicked number) as Excel or CSV."""
    exporter = SettlementExporter()
    if fmt not in exporter.formats:
        abort(404)
    c = container()
    snapshot = c.cases.snapshot()
    criteria = c.filter_parser.parse(request.args)
    report = _report(snapshot, criteria)
    selection = Selection.from_args(request.args)
    rows = selection.apply(report["cases"])

    filters = [f"Firm: {', '.join(sorted(criteria.multi['firm']))}"] if criteria.multi.get("firm") else []
    filters += [f"{c.settlement_reductions.filter_label(k)}: {', '.join(sorted(criteria.multi[k]))}"
                for k in c.settlement_reductions.filter_columns if criteria.multi.get(k)]
    info = [
        ("Year", str(report["year"])),
        ("Showing", selection.describe()),
        ("Filters", "; ".join(filters) or "None (all firms)"),
        ("Rows", str(len(rows))),
        ("Exported", f"{datetime.now():%m/%d/%Y %I:%M %p}"),
        ("Data pulled", snapshot.loaded_at.strftime("%m/%d/%Y %I:%M %p")),
        ("Settled", "Settlement (Settlement/Tendered Date) + UM (UM Date), each in the month of its own date. "
                    + ("Each case is one row (both amounts added; Settled In = its first settlement month)."
                       if selection.once else "A case settled in two months has one row per month.")),
        ("Reduction status", "; ".join(f"{v}" for v in STATE_LABELS.values())
         + ". Complete dates are recorded in GHL from " + (report.get("stamps_since") or "—") + "."),
    ]
    mimetype, extension = exporter.formats[fmt]
    name = f"Settlement_Reductions_{report['year']}_{datetime.now():%Y-%m-%d_%H%M}.{extension}"
    return Response(exporter.render(fmt, rows, info), mimetype=mimetype,
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
