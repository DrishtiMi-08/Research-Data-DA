"""Outgoing account emails (verification, password reset).

With RESEND_API_KEY set, sends through Resend's HTTP API. Without it (local
development), the email is printed to the log instead, so the links can be
copied from `docker compose logs api`.
"""

import os

import requests

RESEND_URL = "https://api.resend.com/emails"


def is_production() -> bool:
    return os.environ.get("APP_ENV", "development").lower() == "production"


def check_config() -> None:
    """Fail closed: in production, printing emails would put sign-in and reset
    links (which act like passwords) into server logs. Refuse instead."""
    if is_production() and not os.environ.get("RESEND_API_KEY"):
        raise RuntimeError("APP_ENV=production requires RESEND_API_KEY: account emails would otherwise be written to logs")


def send_email(to: str, subject: str, text: str) -> None:
    check_config()
    api_key = os.environ.get("RESEND_API_KEY")
    if not api_key:
        print(f"[mailer] (dev mode, not sent) To: {to}\nSubject: {subject}\n\n{text}\n[mailer] ---- end ----")
        return
    resp = requests.post(
        RESEND_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"from": os.environ.get("MAIL_FROM", "Research Data Discovery <onboarding@resend.dev>"),
              "to": [to], "subject": subject, "text": text},
        timeout=15,
    )
    if resp.status_code >= 400:
        print(f"[mailer] Resend returned {resp.status_code}: {resp.text[:200]}")
