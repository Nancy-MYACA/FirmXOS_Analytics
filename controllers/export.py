"""
controllers/export.py — Download the filtered client list (every field).
"""

from __future__ import annotations

from datetime import datetime

from flask import Blueprint, Response, abort, current_app, request
from flask_login import login_required

from services.container import container
from services.table_service import TableQuery

export_bp = Blueprint("export", __name__, url_prefix="/export")


@export_bp.get("/<fmt>")
@login_required
def download(fmt: str):
    c = container()
    exporter = c.exports.get(fmt)
    if exporter is None:
        abort(404)
    cfg = current_app.config
    snapshot = c.cases.snapshot()
    cases = c.case_filter.apply(snapshot.cases, c.filter_parser.parse(request.args))
    cases = c.table.sort(cases, TableQuery.from_args(request.args, c.catalog, cfg["PAGE_SIZE_OPTIONS"], cfg["DEFAULT_PAGE_SIZE"]))
    filename = f"FirmXOS_Client_List_{datetime.now():%Y-%m-%d_%H%M}.{exporter.extension}"
    return Response(
        exporter.render(cases),
        mimetype=exporter.mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )
