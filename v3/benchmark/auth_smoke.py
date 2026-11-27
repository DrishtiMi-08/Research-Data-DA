"""Live check of accounts on the running Docker stack (real HTTP, real Redis/Postgres).

    python benchmark/auth_smoke.py

Signs up two users, reads the verification links from the API container's log
(dev mode prints emails instead of sending them), verifies, signs in, and checks
that each user sees only their own searches and that CSRF and sign-out work.
"""

import re
import subprocess
import time
import uuid

import requests

BASE = "http://localhost:8000"
PASSWORD = "live smoke test passphrase"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {label} {detail}")
    if not ok:
        raise SystemExit(1)


def verification_token(email: str) -> str:
    for _ in range(20):
        log = subprocess.run(["docker", "compose", "logs", "api", "--since", "5m"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
        blocks = re.findall(rf"To: {re.escape(email)}.*?verify-email\?token=([A-Za-z0-9_\-]+)", log, re.S)
        if blocks:
            return blocks[-1]
        time.sleep(0.5)
    raise SystemExit(f"no verification email for {email} in the API log")


def new_user() -> tuple[requests.Session, str]:
    s = requests.Session()
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.org"
    r = s.post(f"{BASE}/auth/signup", json={"email": email, "password": PASSWORD})
    check(f"signup {email}", r.status_code == 201, str(r.status_code))
    check("login refused before verification", s.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD}).status_code == 403)
    r = s.post(f"{BASE}/auth/verify-email", json={"token": verification_token(email)})
    check("verify via emailed link signs in", r.status_code == 200 and "rdd_session" in s.cookies)
    return s, email


def csrf(s: requests.Session) -> dict:
    return {"X-CSRF-Token": s.cookies.get("rdd_csrf", "")}


check("health is public", requests.get(f"{BASE}/health").status_code == 200)
check("data routes need sign-in", requests.get(f"{BASE}/jobs").status_code == 401)
providers = requests.get(f"{BASE}/auth/providers").json()
print("   configured sign-in providers:", providers)

alice, alice_email = new_user()
bob, _ = new_user()
check("/auth/me", alice.get(f"{BASE}/auth/me").json()["user"]["email"] == alice_email)

check("search without CSRF header refused", alice.post(f"{BASE}/search", json={"topic": "quantum battery anomaly detection", "limit": 3}).status_code == 403)
r = alice.post(f"{BASE}/search", json={"topic": "quantum battery anomaly detection", "limit": 3}, headers=csrf(alice))
check("search with CSRF header accepted", r.status_code == 202, str(r.status_code))
job_id = r.json()["job_id"]

check("owner sees the job", alice.get(f"{BASE}/jobs/{job_id}").status_code == 200)
check("other user gets 404", bob.get(f"{BASE}/jobs/{job_id}").status_code == 404)
check("job list is per user", [j["job_id"] for j in bob.get(f"{BASE}/jobs").json()["jobs"]] == [])

fresh = requests.Session()
check("password sign-in", fresh.post(f"{BASE}/auth/login", json={"email": alice_email, "password": PASSWORD}).status_code == 200)
check("sign-out", fresh.post(f"{BASE}/auth/logout", json={}, headers=csrf(fresh)).status_code == 200)
check("signed out session is dead", fresh.get(f"{BASE}/auth/me").status_code == 401)
print("all live account checks passed")
