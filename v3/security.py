"""Passwords, sessions, CSRF, login throttling and per-user quotas.

Sessions: a random token in an httpOnly cookie; Redis holds the session data
under the token's SHA-256 (a Redis dump can't be replayed as cookies). Sliding
expiry (SESSION_TTL_SECONDS, default 7 days) with a 30-day absolute cap.
Logging out deletes the session; a password reset deletes all of a user's sessions.

CSRF: each session has its own random CSRF token, sent to the browser in a
readable cookie. Every state-changing request authenticated by the session
cookie must echo it in the X-CSRF-Token header. Requests with the admin
X-API-Key carry no cookies and are exempt.
"""

import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response

SESSION_COOKIE = "rdd_session"
CSRF_COOKIE = "rdd_csrf"
SESSION_MAX_AGE = 30 * 24 * 3600
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

MAX_FAILS_PER_EMAIL = 5     # per 15 minutes
MAX_FAILS_PER_IP = 30
FAIL_WINDOW = 15 * 60


def session_ttl() -> int:
    return int(os.environ.get("SESSION_TTL_SECONDS", str(7 * 24 * 3600)))


# ---------- passwords ----------

_hasher = PasswordHasher()  # argon2id, RFC 9106 low-memory profile
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Constant-ish time: an unknown user still costs one argon2 verification,
    so response time doesn't reveal which emails have accounts."""
    try:
        ok = _hasher.verify(stored_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return ok and stored_hash is not None


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


# ---------- Redis ----------

_redis = None
_redis_url = None


def redis_client():
    global _redis, _redis_url
    url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    if _redis is None or url != _redis_url:
        import redis

        _redis = redis.Redis.from_url(url, socket_timeout=3, decode_responses=True)
        _redis_url = url
    return _redis


# ---------- sessions ----------

def create_session(user_id: int) -> tuple[str, str]:
    """Returns (session token, CSRF token)."""
    token, csrf = new_token(), new_token()
    key = f"sess:{token_hash(token)}"
    r = redis_client()
    r.set(key, json.dumps({"uid": user_id, "csrf": csrf, "created": int(time.time())}), ex=session_ttl())
    r.sadd(f"usess:{user_id}", key)
    r.expire(f"usess:{user_id}", SESSION_MAX_AGE)
    return token, csrf


def get_session(token: str | None) -> dict | None:
    if not token:
        return None
    r = redis_client()
    key = f"sess:{token_hash(token)}"
    raw = r.get(key)
    if raw is None:
        return None
    data = json.loads(raw)
    if time.time() - data["created"] > SESSION_MAX_AGE:
        r.delete(key)
        return None
    r.expire(key, session_ttl())  # sliding expiry
    return data


def delete_session(token: str | None) -> None:
    if not token:
        return
    r = redis_client()
    key = f"sess:{token_hash(token)}"
    raw = r.get(key)
    r.delete(key)
    if raw:
        r.srem(f"usess:{json.loads(raw)['uid']}", key)


def revoke_all_sessions(user_id: int) -> None:
    r = redis_client()
    keys = r.smembers(f"usess:{user_id}")
    if keys:
        r.delete(*keys)
    r.delete(f"usess:{user_id}")


def _cookie_flags() -> dict:
    return {
        "secure": os.environ.get("COOKIE_SECURE", "false").lower() == "true",
        "samesite": os.environ.get("COOKIE_SAMESITE", "lax"),
        "path": "/",
    }


def set_auth_cookies(response: Response, token: str, csrf: str) -> None:
    flags = _cookie_flags()
    response.set_cookie(SESSION_COOKIE, token, max_age=session_ttl(), httponly=True, **flags)
    response.set_cookie(CSRF_COOKIE, csrf, max_age=session_ttl(), httponly=False, **flags)


def clear_auth_cookies(response: Response) -> None:
    flags = _cookie_flags()
    response.delete_cookie(SESSION_COOKIE, path=flags["path"], secure=flags["secure"], samesite=flags["samesite"])
    response.delete_cookie(CSRF_COOKIE, path=flags["path"], secure=flags["secure"], samesite=flags["samesite"])


# ---------- who is calling ----------

@dataclass(frozen=True)
class Principal:
    user_id: int | None   # None for the admin API key
    is_admin: bool
    via: str              # "session" | "api_key"


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def get_principal(request: Request) -> Principal:
    """Admin via X-API-Key (scripts, tests), otherwise a user session cookie.
    Enforces CSRF on state-changing requests that use the cookie."""
    header_key = request.headers.get("x-api-key")
    if header_key is not None:
        api_key = os.environ.get("API_KEY")
        if api_key and _same(header_key, api_key):
            return Principal(None, True, "api_key")
        raise HTTPException(401, "invalid X-API-Key")

    try:
        data = get_session(request.cookies.get(SESSION_COOKIE))
    except Exception:
        raise HTTPException(503, "session store unavailable")
    if data is None:
        raise HTTPException(401, "not signed in")

    if request.method in UNSAFE_METHODS and not _same(request.headers.get("x-csrf-token", ""), data["csrf"]):
        raise HTTPException(403, "missing or invalid CSRF token")

    from db import SessionLocal
    from models import User

    with SessionLocal() as db:
        user = db.get(User, data["uid"])
    if user is None or not user.is_active:
        raise HTTPException(401, "account not found or disabled")
    return Principal(user.id, False, "session")


def require_user(principal: Principal = Depends(get_principal)) -> Principal:
    if principal.user_id is None:
        raise HTTPException(403, "this endpoint needs a signed-in user, not the admin key")
    return principal


# ---------- throttling and quotas ----------

def _email_key(email: str) -> str:
    return f"loginfail:email:{token_hash(email.strip().lower())}"


def check_login_throttle(email: str, ip: str) -> None:
    r = redis_client()
    if int(r.get(_email_key(email)) or 0) >= MAX_FAILS_PER_EMAIL or int(r.get(f"loginfail:ip:{ip}") or 0) >= MAX_FAILS_PER_IP:
        raise HTTPException(429, "too many failed sign-in attempts; wait 15 minutes or reset your password",
                            headers={"Retry-After": str(FAIL_WINDOW)})


def record_login_failure(email: str, ip: str) -> None:
    r = redis_client()
    for key in (_email_key(email), f"loginfail:ip:{ip}"):
        if r.incr(key) == 1:
            r.expire(key, FAIL_WINDOW)


def clear_login_failures(email: str) -> None:
    redis_client().delete(_email_key(email))


def consume_search_quota(user_id: int) -> None:
    """Free LLM and search quotas are shared by every user; cap searches per user per day."""
    limit = int(os.environ.get("SEARCH_QUOTA_PER_DAY", "20"))
    key = f"quota:search:{user_id}:{datetime.now(timezone.utc):%Y%m%d}"
    r = redis_client()
    used = r.incr(key)
    if used == 1:
        r.expire(key, 2 * 24 * 3600)
    if used > limit:
        raise HTTPException(429, f"daily limit of {limit} searches reached; it resets at midnight UTC")
