"""Dashboard password hashing and signed session cookies (no extra dependencies)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets as pysecrets
import time

ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = pysecrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2${ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, iters, salt, digest = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(iters))
        return hmac.compare_digest(calc, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def new_session_key() -> str:
    return pysecrets.token_urlsafe(32)


def make_session(key: str, days: int = 30, now: float | None = None) -> str:
    expires = int((now or time.time()) + days * 86400)
    payload = f"v1.{expires}"
    sig = hmac.new(key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def session_expires(key: str, token: str | None, now: float | None = None) -> int | None:
    """The expiry time (Unix seconds) of a valid session token, or None if it's invalid or expired."""
    if not check_session(key, token, now):
        return None
    return int(token.split(".")[1])


def check_session(key: str, token: str | None, now: float | None = None) -> bool:
    if not token or not key:
        return False
    try:
        version, expires, sig = token.split(".")
    except ValueError:
        return False
    payload = f"{version}.{expires}"
    good = hmac.new(key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, sig):
        return False
    try:
        return int(expires) > (now or time.time())
    except ValueError:
        return False
