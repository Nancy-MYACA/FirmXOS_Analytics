"""
controllers/dashboard.py — The dashboard page (server-rendered shell; data loads via /api).
"""

from __future__ import annotations

from flask import Blueprint, render_template
from flask_login import login_required

from services.container import container

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
@login_required
def index():
    return render_template("dashboard/index.html", sections=container().catalog.sections)
