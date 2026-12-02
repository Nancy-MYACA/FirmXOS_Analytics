"""
models/user.py — Users allowed into the dashboard.

AppUser reads the shared FirmXOS app_users table (accounts and passwords are
owned by FirmXOS_Auth; this app only reads). Effective role here is the
app_permissions row for this app's key if present (including the 'none'
sentinel, which blocks access), otherwise the account's global role.

LocalDevUser is the stand-in used only when LOCAL_DEV_NO_AUTH=1 on a
laptop (never on Vercel). Both expose the same interface, so controllers
don't care which one they get.
"""

from __future__ import annotations

from typing import Optional

from flask_login import UserMixin

from models.base import DatabasePool

_SELECT = """
    SELECT u.id, u.username, u.email, u.password_hash,
           COALESCE(p.role, u.role) AS role, u.is_active
    FROM app_users u
    LEFT JOIN app_permissions p ON p.user_id = u.id AND p.app_name = %s
"""


class AppUser(UserMixin):
    def __init__(self, data: dict) -> None:
        self.id: str = str(data.get("id", ""))
        self.username: str = data.get("username", "")
        self.email: str = data.get("email", "") or ""
        self.password_hash: str = data.get("password_hash", "") or ""
        self.role: str = data.get("role") or "viewer"
        self._is_active: bool = bool(data.get("is_active", True))

    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return self._is_active

    @property
    def has_access(self) -> bool:
        return self._is_active and self.role != "none"

    def get_id(self) -> str:
        return self.id

    def is_admin(self) -> bool:
        return self.role == "admin"

    def is_manager_or_above(self) -> bool:
        return self.role in ("admin", "manager")


class LocalDevUser(AppUser):
    """Offline stand-in for local runs without DATABASE_URL."""

    ID = "local-dev"

    def __init__(self) -> None:
        super().__init__({"id": self.ID, "username": "local", "role": "admin", "is_active": True})


class AppUserRepository:
    """Raw-SQL access to app_users, scoped to this app's permission key."""

    def __init__(self, app_permission_key: str):
        self._app_key = app_permission_key

    def get_by_id(self, user_id: str) -> Optional[AppUser]:
        with DatabasePool.cursor() as cur:
            cur.execute(_SELECT + " WHERE u.id = %s AND u.is_active = TRUE", (self._app_key, user_id))
            row = cur.fetchone()
        return AppUser(row) if row else None

    def get_by_username(self, username: str) -> Optional[AppUser]:
        with DatabasePool.cursor() as cur:
            cur.execute(_SELECT + " WHERE u.username = %s", (self._app_key, username))
            row = cur.fetchone()
        return AppUser(row) if row else None

    def update_last_login(self, user_id: str) -> None:
        with DatabasePool.cursor(commit=True) as cur:
            cur.execute("UPDATE app_users SET last_login = NOW() WHERE id = %s", (user_id,))
