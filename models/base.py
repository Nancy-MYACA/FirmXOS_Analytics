"""
models/base.py — PostgreSQL connection using pg8000 (used only for login).

Identical connection pattern to FirmXOS_Attendance/models/base.py and
FirmXOS_Auth/models/base.py by design: every FirmXOS tool authenticates
against the same shared app_users table through the same DATABASE_URL.
pg8000 is pure Python, so it runs on Vercel's serverless runtime.

For Vercel, use the Supabase Transaction Pooler URL (port 6543):
  postgresql://postgres.<ref>:[PASSWORD]@aws-0-us-west-1.pooler.supabase.com:6543/postgres?sslmode=require
"""

from __future__ import annotations

import os
import ssl
from contextlib import contextmanager
from typing import List, Optional
from urllib.parse import unquote, urlparse

import pg8000.dbapi as pg8000


def _parse_url(url: str) -> dict:
    p = urlparse(url)
    params: dict = {
        "host": p.hostname,
        "port": p.port or 5432,
        "database": p.path.lstrip("/"),
        "user": unquote(p.username or ""),
        "password": unquote(p.password or ""),
    }
    if "sslmode=require" in url or "sslmode=prefer" in url:
        params["ssl_context"] = ssl.create_default_context()
    return params


def database_configured() -> bool:
    return bool(os.environ.get("DATABASE_URL", "").strip())


def _connect():
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise EnvironmentError("DATABASE_URL must be set (Supabase → Settings → Database → Connection string).")
    return pg8000.connect(**_parse_url(url))


class _DictCursor:
    """pg8000 cursor that returns rows as dicts (RealDictCursor-style)."""

    def __init__(self, raw):
        self._cur = raw
        self._cols: Optional[List[str]] = None

    def execute(self, sql: str, params=None):
        self._cur.execute(sql, list(params) if params else [])
        self._cols = [d[0] for d in self._cur.description] if self._cur.description else None

    def fetchone(self) -> Optional[dict]:
        row = self._cur.fetchone()
        if row is None or not self._cols:
            return None
        return dict(zip(self._cols, row))

    def close(self):
        self._cur.close()


class DatabasePool:
    """Fresh connection per operation — correct for serverless."""

    @classmethod
    @contextmanager
    def cursor(cls, commit: bool = False):
        conn = _connect()
        try:
            raw = conn.cursor()
            cur = _DictCursor(raw)
            yield cur
            raw.close()
            if commit:
                conn.commit()
            else:
                conn.rollback()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
