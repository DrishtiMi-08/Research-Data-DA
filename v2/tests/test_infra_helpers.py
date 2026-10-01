import http_utils
import ratelimit
from sections import select_relevant_passages


def test_finds_data_availability_section_and_keyword_sentences():
    text = (
        "Intro text about nothing.\n"
        "We evaluate on the QM9 data set. Unrelated sentence here.\n"
        "3. Data availability\nThe data is available at https://zenodo.org/records/1 or upon request.\n"
        "4. References\n"
    )
    out = select_relevant_passages(text)
    assert "[Data availability section]" in out
    assert "zenodo.org/records/1" in out
    assert "QM9 data set" in out
    assert "Unrelated sentence" not in out


class FakeRedis:
    def __init__(self):
        self.counts = {}

    def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def expire(self, key, seconds):
        pass


def test_ratelimit_enforces_per_minute_budget(monkeypatch):
    monkeypatch.setenv("FOO_RPM", "2")
    monkeypatch.setattr(ratelimit, "_redis_client", lambda: FakeRedis())
    fake = FakeRedis()
    monkeypatch.setattr(ratelimit, "_redis_client", lambda: fake)
    monkeypatch.setattr(ratelimit.time, "time", lambda: 1000.0)
    assert [ratelimit.try_acquire("foo") for _ in range(4)] == [True, True, False, False]


def test_ratelimit_off_without_config(monkeypatch):
    monkeypatch.delenv("FOO_RPM", raising=False)
    assert ratelimit.try_acquire("foo") is True


def test_ratelimit_fails_open_when_redis_is_down(monkeypatch):
    class Broken:
        def incr(self, key):
            raise ConnectionError

    monkeypatch.setenv("FOO_RPM", "1")
    monkeypatch.setattr(ratelimit, "_redis_client", lambda: Broken())
    assert ratelimit.try_acquire("foo") is True


class Resp:
    def __init__(self, status, headers=None):
        self.status_code = status
        self.headers = headers or {}


def test_get_with_retry_retries_429_then_returns_success(monkeypatch):
    responses = iter([Resp(429, {"Retry-After": "1"}), Resp(503), Resp(200)])
    sleeps = []
    monkeypatch.setattr(http_utils.requests, "get", lambda *a, **k: next(responses))
    monkeypatch.setattr(http_utils.time, "sleep", sleeps.append)
    assert http_utils.get_with_retry("http://x").status_code == 200
    assert sleeps == [1, 2]


def test_get_with_retry_returns_last_response_when_exhausted(monkeypatch):
    monkeypatch.setattr(http_utils.requests, "get", lambda *a, **k: Resp(500))
    monkeypatch.setattr(http_utils.time, "sleep", lambda s: None)
    assert http_utils.get_with_retry("http://x", attempts=2).status_code == 500
