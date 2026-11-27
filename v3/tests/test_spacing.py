"""ratelimit.wait_turn: per-request spacing (Semantic Scholar allows 1 request/second per key)."""

import time

import ratelimit


def test_calls_are_spaced_without_redis(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(ratelimit, "_client", None)
    ratelimit._last_call.clear()
    t0 = time.monotonic()
    for _ in range(3):
        ratelimit.wait_turn("svc-test", 0.2)
    assert time.monotonic() - t0 >= 0.39  # 3 calls -> at least 2 gaps


def test_calls_are_spaced_across_processes_via_redis(integration):
    # `integration` points REDIS_URL at the test Redis (db 15) and flushes it.
    ratelimit._client = None
    t0 = time.monotonic()
    for _ in range(3):
        ratelimit.wait_turn("svc-test-redis", 0.2)
    assert time.monotonic() - t0 >= 0.39
    ratelimit._client = None


def test_gives_up_waiting_after_max_wait(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(ratelimit, "_client", None)
    ratelimit._last_call.clear()
    ratelimit.wait_turn("svc-slow", 60)
    t0 = time.monotonic()
    ratelimit.wait_turn("svc-slow", 60, max_wait_s=0.1)
    assert time.monotonic() - t0 < 1
