"""Shared HTTP GET with retry/backoff for the flaky free APIs we depend on."""

import time

import requests

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_S = 30


def _retry_delay(resp: requests.Response, attempt: int) -> float:
    header = resp.headers.get("Retry-After", "")
    if header.isdigit():
        return min(int(header), MAX_RETRY_AFTER_S)
    return 2**attempt


def get_with_retry(
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    timeout: float = 15,
    attempts: int = 3,
) -> requests.Response:
    """GET, retrying network errors and 429/5xx. Returns the last response
    (caller decides what to do with a non-2xx); re-raises the last network
    error if every attempt failed."""
    for attempt in range(attempts):
        is_last = attempt == attempts - 1
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        except requests.RequestException:
            if is_last:
                raise
            time.sleep(2**attempt)
            continue
        if resp.status_code in RETRYABLE_STATUS and not is_last:
            if resp.status_code == 429 and _retry_delay(resp, attempt) >= MAX_RETRY_AFTER_S and "budget" in resp.text.lower():
                return resp  # a daily budget is exhausted: retrying in seconds can't help
            time.sleep(_retry_delay(resp, attempt))
            continue
        return resp
    raise AssertionError("unreachable")
