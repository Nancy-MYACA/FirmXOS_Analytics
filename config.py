"""
config.py — Environment-based application configuration.

Same shape as the other FirmXOS tools (FirmXOS_Attendance/config.py,
FirmXOS_Auth/config.py): a base Config, Development/Production variants,
and get_config() which validates production secrets at startup.

GHL credentials are NOT read here. Each firm's key/location is read by
models/firm.py from GHL_<PREFIX>_API_KEY / GHL_<PREFIX>_LOCATION_ID so that
adding a firm is a mappings/firms.json edit, not a code change.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

_FALLBACK_SECRET = "dev-secret-key-change-in-production"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def running_on_vercel() -> bool:
    """Vercel always sets VERCEL=1 inside its functions."""
    return bool(os.environ.get("VERCEL"))


class Config:
    """Base configuration shared across environments."""

    APP_NAME: str = "FirmXOS Case Dashboard"
    # Key used in FirmXOS_Auth app_permissions / constants.APP_CHOICES. This dashboard is the
    # Portal's "FirmXOS Analytics" card (analytics_tool), so that card's access list applies here.
    APP_PERMISSION_KEY: str = os.environ.get("APP_PERMISSION_KEY", "analytics_tool")

    SECRET_KEY: str = os.environ.get("SECRET_KEY", _FALLBACK_SECRET)
    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = "Lax"
    PERMANENT_SESSION_LIFETIME: int = 86400  # 24 hours
    WTF_CSRF_ENABLED: bool = True
    WTF_CSRF_TIME_LIMIT: int = 3600

    # ── Mappings (layout + firms) ───────────────────────────────────────────
    COLUMNS_FILE: Path = BASE_DIR / "mappings" / "columns.json"
    FIRMS_FILE: Path = BASE_DIR / "mappings" / "firms.json"
    SUMMARY_FILE: Path = BASE_DIR / "mappings" / "summary.json"
    # Settlement and Reductions tab: amount parts + which statuses mean "reductions complete".
    SETTLEMENT_REDUCTIONS_FILE: Path = BASE_DIR / "mappings" / "settlement_reductions.json"
    # Referral-source rollups for the New Leads tab (same file as FirmXos Data Tracking's).
    REFERRAL_ALIASES_FILE: Path = BASE_DIR / "mappings" / "referral_source_aliases.json"

    # ── GHL (read-only) ─────────────────────────────────────────────────────
    GHL_BASE_URL: str = os.environ.get("GHL_BASE_URL", "https://services.leadconnectorhq.com").rstrip("/")
    GHL_API_VERSION: str = os.environ.get("GHL_API_VERSION", "2021-07-28")
    GHL_APP_URL: str = os.environ.get("GHL_APP_URL", "https://app.gohighlevel.com").rstrip("/")
    # Contacts per search page. DTL carries ~1,400 custom fields per contact, so 500/page
    # is ~18 MB per response and big responses get cut off on slower links; 100/page is
    # ~3.5 MB and just as fast overall because pages download in parallel.
    GHL_PAGE_LIMIT: int = _env_int("GHL_PAGE_LIMIT", 100)
    GHL_MAX_WORKERS: int = _env_int("GHL_MAX_WORKERS", 4)       # parallel pages per firm
    GHL_TIMEOUT_SECONDS: int = _env_int("GHL_TIMEOUT_SECONDS", 60)
    GHL_MAX_RETRY_SECONDS: int = _env_int("GHL_MAX_RETRY_SECONDS", 90)

    # ── Clio (read-only, for firms with no GHL sub-account) ─────────────────
    CLIO_API_URL: str = os.environ.get("CLIO_API_URL", "https://app.clio.com/api/v4").rstrip("/")
    CLIO_APP_URL: str = os.environ.get("CLIO_APP_URL", "https://app.clio.com").rstrip("/")

    # How long a loaded snapshot is reused before GHL is read again.
    CACHE_TTL_SECONDS: int = _env_int("CACHE_TTL_SECONDS", 900)

    # ── New Leads + Pipeline & Stage tabs ───────────────────────────────────
    # "Refresh" on those tabs is ignored if their data is younger than this (protects
    # GHL's rate limit, which n8n and the syncs share).
    INTAKE_MIN_REFRESH_SECONDS: int = _env_int("INTAKE_MIN_REFRESH_SECONDS", 60)
    # New Leads counts "today", "yesterday" and "this month" in this time zone.
    REPORT_TIMEZONE: str = os.environ.get("REPORT_TIMEZONE", "America/New_York")

    # ── Auth ────────────────────────────────────────────────────────────────
    # Local-only escape hatch so the dashboard can be run on a laptop before
    # DATABASE_URL is set. It is ignored on Vercel, so production always
    # requires a real FirmXOS login.
    AUTH_DISABLED: bool = _env_bool("LOCAL_DEV_NO_AUTH") and not running_on_vercel()

    # FirmXOS Portal single sign-on (same secret in every FirmXOS app).
    SSO_SHARED_SECRET: str = os.environ.get("SSO_SHARED_SECRET", "")
    SSO_TOKEN_MAX_AGE: int = _env_int("SSO_TOKEN_MAX_AGE", 45)
    FIRMXOS_PORTAL_URL: str = os.environ.get("FIRMXOS_PORTAL_URL", "").rstrip("/")

    # ── Table / export ──────────────────────────────────────────────────────
    PAGE_SIZE_OPTIONS: tuple = (25, 50, 100, 250)
    DEFAULT_PAGE_SIZE: int = 50


class DevelopmentConfig(Config):
    DEBUG: bool = True
    SESSION_COOKIE_SECURE: bool = False


class ProductionConfig(Config):
    DEBUG: bool = False
    SESSION_COOKIE_SECURE: bool = True

    @classmethod
    def validate(cls) -> None:
        """Raise at startup if critical env vars are missing in production."""
        if cls.SECRET_KEY == _FALLBACK_SECRET or len(cls.SECRET_KEY or "") < 32:
            raise EnvironmentError(
                "SECRET_KEY must be set to a random value of at least 32 characters in production. "
                "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
            )


_CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": ProductionConfig,
}


def get_config(env: str | None = None) -> type[Config]:
    """Return the config class for FLASK_ENV (or the given name)."""
    env = env or os.environ.get("FLASK_ENV", "default")
    cfg = _CONFIG_MAP.get(env, ProductionConfig)
    if cfg is ProductionConfig:
        ProductionConfig.validate()
    return cfg
