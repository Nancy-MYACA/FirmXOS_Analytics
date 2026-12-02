"""
services/auth_service.py — Password check against the shared FirmXOS accounts.

HTTP concerns (forms, redirects, flashes) live in controllers/auth.py.
Account creation and password resets belong to FirmXOS_Auth.
"""

from __future__ import annotations

from typing import Optional, Tuple

import bcrypt

from models.user import AppUser, AppUserRepository


class AuthService:
    def __init__(self, users: AppUserRepository):
        self._users = users

    @staticmethod
    def verify_password(plain: str, hashed: str) -> bool:
        try:
            return bcrypt.checkpw(plain.encode(), hashed.encode())
        except ValueError:   # malformed hash in the table
            return False

    def authenticate(self, username: str, password: str) -> Tuple[Optional[AppUser], str]:
        """Returns (user, message). user is None when login must be refused."""
        if not username or not password:
            return None, "Username and password are required."
        user = self._users.get_by_username(username.strip())
        if user is None or not self.verify_password(password, user.password_hash):
            return None, "Invalid username or password."
        if not user.is_active:
            return None, "This account has been deactivated. Contact your administrator."
        if not user.has_access:
            return None, "Your account doesn't have access to this tool. Contact an admin if that's unexpected."
        self._users.update_last_login(user.id)
        return user, f"Welcome, {user.username}!"
