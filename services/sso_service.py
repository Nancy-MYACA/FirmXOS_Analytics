"""
services/sso_service.py — Verify FirmXOS Portal launch tokens.

Same contract as FirmXOS_Auth/services/sso_service.py (and the copy in every
FirmXOS app): an itsdangerous timed signature over {"uid", "app"} signed
with SSO_SHARED_SECRET. This app only verifies; FirmXOS_Auth issues.
Fails closed — any doubt returns None and the visitor sees the login form.
"""

from __future__ import annotations

from typing import Optional

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

_SALT = "firmxos-sso"


def verify_launch_token(token: str, expected_app_name: str, max_age: Optional[int] = None) -> Optional[str]:
    secret = current_app.config.get("SSO_SHARED_SECRET", "")
    if not token or not secret:
        return None
    ttl = max_age if max_age is not None else current_app.config.get("SSO_TOKEN_MAX_AGE", 45)
    try:
        data = URLSafeTimedSerializer(secret, salt=_SALT).loads(token, max_age=ttl)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict) or data.get("app") != expected_app_name:
        return None
    uid = data.get("uid")
    return str(uid) if uid else None
