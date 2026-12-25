"""Single-administrator login with server-side sessions."""

import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request

from .config import Settings
from .db import Database

COOKIE = "monitor_session"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Auth:
    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db

    def password_matches(self, password: str) -> bool:
        return hmac.compare_digest(_hash(password), _hash(self.settings.admin_password))

    def create_session(self) -> str:
        """Only a hash is stored, so a leaked database does not leak usable sessions."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.db.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            db.execute(
                "INSERT INTO sessions VALUES (?, ?)",
                (_hash(token), now + self.settings.session_hours * 3600),
            )
        return token

    def end_session(self, token: str) -> None:
        with self.db.connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))

    def require(self, request: Request) -> None:
        """Route dependency: refuses requests that carry no valid session."""
        token = request.cookies.get(COOKIE, "")
        with self.db.connect() as db:
            found = db.execute(
                "SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at > ?",
                (_hash(token), time.time()),
            ).fetchone()
        if not found:
            raise HTTPException(401, "Sign in to continue.")


def require_app_request(request: Request) -> None:
    """Blocks cross-site form posts: other sites cannot add this header to a request."""
    if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "app":
        raise HTTPException(403, "This request did not come from the app.")
