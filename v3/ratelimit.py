"""Cross-process rate limiting via Redis, so parallel Celery workers share one
budget per external service instead of each discovering the limit by hitting it.

Configured per service with <NAME>_RPM env vars (e.g. GEMINI_RPM=5). No env var,
or no REDIS_URL (CLI mode), means no limiting. Fixed one-minute windows: a burst
straddling a window boundary can briefly exceed the limit, and callers already
handle a real 429, so this is a courtesy limiter rather than a hard guarantee.
Fails open if Redis is unreachable.
"""

import os
import time

_client = None


def _redis_client():
    global _client
    url = os.environ.get("REDIS_URL")
    if not url:
        return None
    if _client is None:
        import redis

        _client = redis.Redis.from_url(url, socket_timeout=2)
    return _client


_last_call: dict[str, float] = {}


def wait_turn(service: str, min_interval_s: float, max_wait_s: float = 30) -> None:
    """Block until at least `min_interval_s` has passed since the previous call
    to `service` by any process (e.g. Semantic Scholar: 1 request/second per
    key). A Redis key with a millisecond TTL acts as the spacing lock; without
    Redis, spacing is per process. Gives up waiting after max_wait_s (the
    caller's 429 handling still applies)."""
    client = _redis_client()
    deadline = time.monotonic() + max_wait_s
    if client is not None:
        try:
            while not client.set(f"spacing:{service}", 1, nx=True, px=int(min_interval_s * 1000)):
                if time.monotonic() > deadline:
                    return
                ttl_ms = client.pttl(f"spacing:{service}")
                time.sleep(max(ttl_ms, 20) / 1000)
            return
        except Exception:
            pass  # fail open to per-process spacing
    gap = _last_call.get(service, 0) + min_interval_s - time.monotonic()
    if gap > 0:
        time.sleep(min(gap, max_wait_s))
    _last_call[service] = time.monotonic()


def try_acquire(service: str) -> bool:
    """True if a call to `service` may proceed now."""
    limit = os.environ.get(f"{service.upper()}_RPM")
    if not limit:
        return True
    client = _redis_client()
    if client is None:
        return True
    key = f"ratelimit:{service}:{int(time.time() // 60)}"
    try:
        count = client.incr(key)
        if count == 1:
            client.expire(key, 120)
        return count <= int(limit)
    except Exception:
        return True
