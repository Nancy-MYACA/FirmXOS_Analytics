"""
controllers/auth.py — Login, logout and FirmXOS Portal single sign-on.
"""

from __future__ import annotations

from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from models.base import database_configured
from services.container import container
from services.sso_service import verify_launch_token

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _safe_next(next_url: str) -> str:
    """Only allow relative redirects (no open redirect to another site)."""
    if not next_url:
        return url_for("dashboard.index")
    parsed = urlparse(next_url)
    if parsed.scheme or parsed.netloc or not next_url.startswith("/"):
        return url_for("dashboard.index")
    return next_url


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        if not database_configured():
            flash("Login is not configured yet (DATABASE_URL is missing).", "danger")
            return render_template("auth/login.html"), 503
        user, message = container().auth.authenticate(
            request.form.get("username", ""), request.form.get("password", "")
        )
        if user:
            login_user(user, remember=True)
            return redirect(_safe_next(request.args.get("next", "")))
        flash(message, "danger")
    return render_template("auth/login.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/sso/consume")
def sso_consume():
    """Portal launch link: verify the signed token, then log in locally. Fails closed."""
    user_id = verify_launch_token(request.args.get("token", ""), current_app.config["APP_PERMISSION_KEY"])
    if not user_id:
        flash("That sign-in link has expired. Please log in.", "danger")
        return redirect(url_for("auth.login"))
    user = container().users.get_by_id(user_id)
    if not user or not user.has_access:
        flash("Your account doesn't have access to this tool. Contact an admin if that's unexpected.", "danger")
        return redirect(url_for("auth.login"))
    login_user(user, remember=True)
    container().users.update_last_login(user.id)
    return redirect(url_for("dashboard.index"))
