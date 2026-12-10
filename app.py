"""
app.py — Flask application factory and Vercel entry point.

FirmXOS Case Dashboard: one organised, read-only view of every case across
the GHL sub-accounts (DTL, Zentory, ZenXOS, CW) and Legacy Zentory + Legacy DTL (Clio),
laid out like Mapping.xlsx, with filters, a KPI summary and a full client-list
export — plus the New Leads and Pipeline & Stage reports (left menu), moved in
from the standalone FirmXos_NewLeads app.

MVC monolith:
  models/       domain objects + data access (GHL read-only API, app_users)
  services/     business logic (mapping, caching, filters, summary, export)
  controllers/  HTTP only (Flask blueprints)
  templates/ + static/   views (HTML, CSS and JS in separate files)

The module-level `app` is what Vercel's Python runtime serves.
Local run: `python app.py` (or "Run Case Dashboard.bat" on Windows).
"""

from __future__ import annotations

import logging

from flask import Flask, jsonify, redirect, request, url_for
from flask_login import LoginManager, current_user, login_user, logout_user
from flask_wtf.csrf import CSRFError, CSRFProtect

from config import get_config
from models.user import LocalDevUser
from services.container import build_container, container, register_container

csrf = CSRFProtect()

_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def create_app(env: str | None = None, case_source=None, firms=None, ghl_repository_for=None) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(get_config(env))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    register_container(app, build_container(app.config, source=case_source, firms=firms,
                                            ghl_repository_for=ghl_repository_for))
    csrf.init_app(app)
    _init_login(app)
    _register_blueprints(app)
    _register_hooks(app)
    _register_errors(app)
    return app


def _init_login(app: Flask) -> None:
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "info"

    @login_manager.user_loader
    def load_user(user_id: str):
        if app.config["AUTH_DISABLED"] and user_id == LocalDevUser.ID:
            return LocalDevUser()
        if app.config["AUTH_DISABLED"]:
            return None
        try:
            return container().users.get_by_id(user_id)
        except EnvironmentError:   # DATABASE_URL not set
            return None

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/") or request.path.startswith("/export/"):
            return jsonify({"error": "login_required"}), 401
        return redirect(url_for("auth.login", next=request.full_path if request.query_string else request.path))


def _register_blueprints(app: Flask) -> None:
    from controllers.api import api_bp
    from controllers.auth import auth_bp
    from controllers.dashboard import dashboard_bp
    from controllers.export import export_bp
    from controllers.intake import intake_bp
    from controllers.settlement import settlement_bp

    for bp in (auth_bp, dashboard_bp, api_bp, export_bp, intake_bp, settlement_bp):
        app.register_blueprint(bp)


def _register_hooks(app: Flask) -> None:
    @app.before_request
    def _session_gate():
        # Local laptop mode: sign in the stand-in user automatically.
        if app.config["AUTH_DISABLED"] and not current_user.is_authenticated:
            login_user(LocalDevUser())
            return None
        # Access revoked in FirmXOS_Auth since login -> sign out on next request.
        if current_user.is_authenticated and not getattr(current_user, "has_access", True):
            logout_user()
            return redirect(url_for("auth.login"))
        return None

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("Content-Security-Policy", _CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.context_processor
    def _globals():
        return {"app_name": app.config["APP_NAME"], "auth_disabled": app.config["AUTH_DISABLED"]}


def _register_errors(app: Flask) -> None:
    def _wants_json() -> bool:
        return request.path.startswith("/api/")

    @app.errorhandler(CSRFError)
    def _csrf(err):
        if _wants_json():
            return jsonify({"error": "csrf", "message": "Your session expired — reload the page."}), 400
        return redirect(url_for("auth.login"))

    @app.errorhandler(404)
    def _not_found(err):
        if _wants_json():
            return jsonify({"error": "not_found"}), 404
        return err

    @app.errorhandler(500)
    def _server_error(err):
        if _wants_json():
            return jsonify({"error": "server_error", "message": "Something went wrong. Try Refresh."}), 500
        return err


app = create_app()  # module-level app for Vercel

if __name__ == "__main__":
    import os

    port = int(os.environ.get("PORT", "5050"))
    app.run(debug=app.config.get("DEBUG", False), host="127.0.0.1", port=port, threaded=True)
