"""
controllers/intake.py — The New Leads and Pipeline & Stage tabs (left menu).

Each page renders instantly as a shell; its JS then loads the slow part (the GHL
pull) from /api/intake/..., so people see a loading state, not a hang. The data
endpoints live under /api/ so an expired session answers 401 JSON (the page JS
sends the user to the login screen) instead of a redirect.
"""

from __future__ import annotations

import logging

from flask import Blueprint, jsonify, render_template, request
from flask_login import login_required

from services.container import container

log = logging.getLogger(__name__)
intake_bp = Blueprint("intake", __name__)


@intake_bp.app_template_filter("lead_count")
def fmt_count(n) -> str:
    """1234 -> '1,234'; 0/None -> an em dash (like the original report)."""
    return "{:,}".format(n) if n else "—"


@intake_bp.app_template_filter("int_commas")
def fmt_int(n) -> str:
    return "{:,}".format(n or 0)


def _wants_refresh() -> bool:
    return request.args.get("refresh") == "1"


# ── Pages ───────────────────────────────────────────────────────────────────
@intake_bp.get("/new-leads")
@login_required
def new_leads():
    return render_template("intake/new_leads.html")


@intake_bp.get("/pipeline-stages")
@login_required
def pipeline_stages():
    return render_template("intake/pipeline_stages.html")


# ── Data ────────────────────────────────────────────────────────────────────
@intake_bp.get("/api/intake/new-leads")
@login_required
def new_leads_content():
    """Server-rendered report fragment (HTML), dropped into the page by new_leads.js."""
    try:
        entry = container().new_leads.get_report(force=_wants_refresh())
    except Exception:
        log.exception("New Leads report failed")
        return render_template("intake/_report_error.html"), 502
    return render_template("intake/_new_leads_content.html", report=entry.value, refreshing=entry.refreshing)


@intake_bp.get("/api/intake/pipeline-stages")
@login_required
def pipeline_stages_data():
    try:
        entry = container().pipeline_stages.get_report(force=_wants_refresh())
    except Exception:
        log.exception("Pipeline & Stage report failed")
        return jsonify(error="The report could not be built. Try Refresh in a minute."), 502
    return jsonify(dict(entry.value, fetchedAt=entry.fetched_at.isoformat(), refreshing=entry.refreshing))
