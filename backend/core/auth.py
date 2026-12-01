"""Server-side demo access control: passcode → signed session, plus rate limits.

The backend is publicly reachable on Vercel, so these replace the old perimeter
(private Docker network + AWS security group):
  - The passcode is checked here, never in the browser.
  - A successful check returns an HMAC-signed, expiring session token (cookie or Bearer).
  - Questions are rate limited per session, per IP and globally, to protect the free LLM quota.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from typing import Dict, Optional, Tuple

from backend.core.settings import is_production
from backend.core.upstash import UpstashRest, upstash_from_env

SESSION_COOKIE = "chatgpi_session"
SESSION_TTL_SECONDS = 12 * 3600
DEV_PASSCODE = "nsw-policy-demo"


class AuthConfigError(RuntimeError):
    pass


def _secret() -> bytes:
    secret = os.getenv("SESSION_SECRET")
    if secret:
        if len(secret) < 32:
            raise AuthConfigError("SESSION_SECRET must be at least 32 characters.")
        return secret.encode()
    if is_production():
        raise AuthConfigError("SESSION_SECRET must be set in production.")
    # Dev only: a per-process secret, so sessions reset when the server restarts.
    global _DEV_SECRET
    if _DEV_SECRET is None:
        _DEV_SECRET = secrets.token_bytes(32)
    return _DEV_SECRET


_DEV_SECRET: Optional[bytes] = None


def _passcode() -> str:
    passcode = os.getenv("DEMO_PASSCODE")
    if passcode:
        return passcode
    if is_production():
        raise AuthConfigError("DEMO_PASSCODE must be set in production.")
    return DEV_PASSCODE


def check_passcode(candidate: str) -> bool:
    return hmac.compare_digest(candidate.encode(), _passcode().encode())


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def issue_session(now: Optional[float] = None) -> Tuple[str, str]:
    """Return (token, session_id)."""
    session_id = secrets.token_urlsafe(16)
    payload = {"sid": session_id, "exp": int((now or time.time()) + SESSION_TTL_SECONDS)}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{signature}", session_id


def verify_session(token: Optional[str], now: Optional[float] = None) -> Optional[str]:
    """Return the session id for a valid, unexpired token, else None."""
    if not token or token.count(".") != 1 or len(token) > 512:
        return None
    body, signature = token.split(".")
    expected = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("exp", 0) < (now or time.time()):
        return None
    sid = payload.get("sid")
    return sid if isinstance(sid, str) else None


class RateLimiter:
    """Fixed-window counters in Upstash Redis, with an in-memory fallback.

    If Redis is unreachable the in-memory counters (per serverless instance) still
    apply, so an outage degrades the limits instead of removing them.
    """

    def __init__(self, redis: Optional[UpstashRest] = None):
        self.redis = redis
        self._local: Dict[str, Tuple[int, float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: int) -> Tuple[bool, int]:
        """Count one hit. Return (allowed, retry_after_seconds)."""
        bucket = f"chatgpi:rl:{key}"
        if self.redis:
            try:
                count, _, ttl = self.redis.pipeline([
                    ["INCR", bucket],
                    ["EXPIRE", bucket, window_seconds, "NX"],
                    ["TTL", bucket],
                ])
                ttl = int(ttl) if ttl and int(ttl) > 0 else window_seconds
                return int(count) <= limit, ttl
            except Exception as e:
                print(f"⚠️ Rate limiter falling back to memory: {type(e).__name__}")
        return self._hit_local(bucket, limit, window_seconds)

    def peek(self, key: str, limit: int) -> Tuple[bool, int]:
        """Check a limit without counting a hit. Return (allowed, retry_after_seconds)."""
        bucket = f"chatgpi:rl:{key}"
        if self.redis:
            try:
                count, ttl = self.redis.pipeline([["GET", bucket], ["TTL", bucket]])
                ttl = int(ttl) if ttl and int(ttl) > 0 else 0
                return int(count or 0) < limit, max(1, ttl)
            except Exception as e:
                print(f"⚠️ Rate limiter falling back to memory: {type(e).__name__}")
        now = time.time()
        with self._lock:
            count, reset_at = self._local.get(bucket, (0, now))
        if now >= reset_at:
            return True, 1
        return count < limit, max(1, int(reset_at - now))

    def _hit_local(self, bucket: str, limit: int, window_seconds: int) -> Tuple[bool, int]:
        now = time.time()
        with self._lock:
            count, reset_at = self._local.get(bucket, (0, now + window_seconds))
            if now >= reset_at:
                count, reset_at = 0, now + window_seconds
            count += 1
            self._local[bucket] = (count, reset_at)
            if len(self._local) > 10_000:
                self._local = {k: v for k, v in self._local.items() if v[1] > now}
        return count <= limit, max(1, int(reset_at - now))


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def question_limits() -> Tuple[Tuple[str, int, int], ...]:
    """(scope, limit, window_seconds) for each question limit."""
    return (
        ("session", _int_env("RATE_LIMIT_SESSION_PER_HOUR", 20), 3600),
        ("ip", _int_env("RATE_LIMIT_IP_PER_DAY", 60), 86400),
        ("global", _int_env("RATE_LIMIT_GLOBAL_PER_DAY", 300), 86400),
    )


AUTH_ATTEMPTS = (5, 15 * 60)  # 5 passcode attempts per 15 minutes per IP


def build_rate_limiter() -> RateLimiter:
    return RateLimiter(upstash_from_env())
