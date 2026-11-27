"""The permission gate, as pure functions so the rules are easy to test.

A download moves previewed -> confirmed -> running -> completed|failed. Data is
only fetched from `running`, and a request only becomes `running` if the
runnable check passes at that moment (enforced again in SQL by the worker).
"""

from datetime import datetime, timedelta

PREVIEW_TTL = timedelta(hours=1)        # how long a preview stays confirmable
CONFIRMATION_TTL = timedelta(hours=1)   # how long a confirmation stays runnable


class GateError(Exception):
    pass


def check_confirmable(status: str, expires_at: datetime, exceeds_limit: bool, now: datetime) -> None:
    if status != "previewed":
        raise GateError(f"request is {status!r}; only a fresh preview can be confirmed")
    if now > expires_at:
        raise GateError("preview expired; request a new preview and review it again")
    if exceeds_limit:
        raise GateError("exceeds the configured download size limit")


def check_runnable(status: str, confirmed_at: datetime | None, now: datetime) -> None:
    if status != "confirmed" or confirmed_at is None:
        raise GateError(f"request is {status!r}, not confirmed by the user")
    if now - confirmed_at > CONFIRMATION_TTL:
        raise GateError("confirmation is too old to run; confirm again")
