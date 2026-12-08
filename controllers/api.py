"""
controllers/api.py — JSON endpoints used by the dashboard's JavaScript.

All endpoints are read-only with respect to GHL. POST /api/refresh only
clears this app's own cache and re-reads GHL.
"""

from __future__ import annotations

from flask import Blueprint, abort, current_app, jsonify, request
from flask_login import login_required

from models.case import CaseSnapshot
from services.container import container
from services.table_service import TableQuery

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _status_payload(snapshot: CaseSnapshot) -> dict:
    service = container().cases
    return {
        "loaded_at": snapshot.loaded_at.isoformat(),
        "ttl_seconds": current_app.config["CACHE_TTL_SECONDS"],
        "refreshing": service.is_refreshing,   # a background re-read of GHL is running
        "firms": [s.to_dict() for s in snapshot.firm_status.values()],
    }


def _filtered():
    c = container()
    snapshot = c.cases.snapshot()
    criteria = c.filter_parser.parse(request.args)
    return snapshot, criteria, c.case_filter.apply(snapshot.cases, criteria)


@api_bp.get("/meta")
@login_required
def meta():
    c = container()
    return jsonify({
        **c.catalog.to_meta(),
        "page_sizes": list(current_app.config["PAGE_SIZE_OPTIONS"]),
        "default_page_size": current_app.config["DEFAULT_PAGE_SIZE"],
        "export_formats": list(c.exports.formats),
        "firms": [{"key": f.key, "label": f.label, "configured": f.is_configured} for f in c.firms.all],
    })


@api_bp.get("/options")
@login_required
def options():
    c = container()
    snapshot = c.cases.snapshot()
    return jsonify({"options": c.options.build(snapshot.cases), "status": _status_payload(snapshot)})


@api_bp.get("/summary")
@login_required
def summary():
    snapshot, criteria, cases = _filtered()
    return jsonify({"summary": container().summary.build(cases, snapshot, criteria), "status": _status_payload(snapshot)})


@api_bp.get("/cases")
@login_required
def cases():
    snapshot, criteria, filtered = _filtered()
    cfg = current_app.config
    query = TableQuery.from_args(request.args, container().catalog, cfg["PAGE_SIZE_OPTIONS"], cfg["DEFAULT_PAGE_SIZE"])
    page = container().table.page(filtered, query)
    page["search_report"] = container().case_filter.list_report(filtered, criteria)   # None unless a list search
    return jsonify(page)


@api_bp.get("/cases/<firm_key>/<contact_id>")
@login_required
def case_detail(firm_key: str, contact_id: str):
    case = container().cases.snapshot().find(firm_key, contact_id)
    if case is None:
        abort(404)
    return jsonify(container().presenter.detail(case))


@api_bp.get("/status")
@login_required
def status():
    """Cheap check the page polls while a background refresh runs. Never reads GHL itself."""
    snapshot = container().cases.cached_snapshot()
    if snapshot is None:
        return jsonify({"status": None})
    return jsonify({"status": _status_payload(snapshot)})


@api_bp.post("/refresh")
@login_required
def refresh():
    snapshot = container().cases.snapshot(force_refresh=True)
    return jsonify({"status": _status_payload(snapshot)})
