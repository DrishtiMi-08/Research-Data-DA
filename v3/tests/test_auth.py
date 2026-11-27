"""End-to-end account and access tests against real Postgres + Redis.
Email sending, Celery dispatch and OAuth providers are faked."""

import re

import pytest
from fastapi.testclient import TestClient

import api
import auth_routes
import mailer
from accounts import Identity

PASSWORD = "correct horse battery"


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda to, subject, text: sent.append({"to": to, "subject": subject, "text": text}))
    return sent


@pytest.fixture
def queued(monkeypatch):
    jobs = []

    class FakeTask:
        def delay(self, *args):
            jobs.append(args)

    monkeypatch.setattr(api, "run_job", FakeTask())
    return jobs


def client() -> TestClient:
    return TestClient(api.app)


def csrf(c: TestClient) -> dict:
    return {"X-CSRF-Token": c.cookies.get("rdd_csrf", "")}


def token_from(mail: dict) -> str:
    return re.search(r"token=([A-Za-z0-9_\-]+)", mail["text"]).group(1)


def signed_up_user(c: TestClient, outbox: list, email="ana@example.org") -> dict:
    assert c.post("/auth/signup", json={"email": email, "password": PASSWORD, "name": "Ana"}).status_code == 201
    r = c.post("/auth/verify-email", json={"token": token_from(outbox[-1])})
    assert r.status_code == 200, r.text
    return r.json()["user"]


# ---------- password accounts ----------

def test_signup_verify_and_me(integration, outbox):
    c = client()
    r = c.post("/auth/signup", json={"email": "Ana@Example.org", "password": PASSWORD})
    assert r.status_code == 201 and r.json()["status"] == "check_email"
    assert outbox[0]["to"] == "ana@example.org" and "verify-email?token=" in outbox[0]["text"]
    assert c.get("/auth/me").status_code == 401  # not signed in until verified

    r = c.post("/auth/verify-email", json={"token": token_from(outbox[0])})
    assert r.status_code == 200
    me = c.get("/auth/me").json()["user"]
    assert me["email"] == "ana@example.org" and me["email_verified"] and me["has_password"]
    assert c.post("/auth/verify-email", json={"token": token_from(outbox[0])}).status_code == 400  # single use


def test_signup_does_not_reveal_existing_accounts(integration, outbox):
    c = client()
    signed_up_user(c, outbox)
    r = client().post("/auth/signup", json={"email": "ana@example.org", "password": "another password 1"})
    assert r.status_code == 201 and r.json()["status"] == "check_email"  # same answer as a new signup
    assert "already has an account" in outbox[-1]["text"]  # the real owner is told instead


def test_login_rules(integration, outbox):
    c = client()
    c.post("/auth/signup", json={"email": "bo@example.org", "password": PASSWORD})
    assert c.post("/auth/login", json={"email": "bo@example.org", "password": PASSWORD}).status_code == 403  # unverified
    c.post("/auth/verify-email", json={"token": token_from(outbox[-1])})

    fresh = client()
    assert fresh.post("/auth/login", json={"email": "bo@example.org", "password": "wrong password!"}).status_code == 401
    assert fresh.post("/auth/login", json={"email": "nobody@example.org", "password": PASSWORD}).json()["detail"] == "invalid email or password"
    r = fresh.post("/auth/login", json={"email": "BO@example.org", "password": PASSWORD})
    assert r.status_code == 200 and "rdd_session" in fresh.cookies and "rdd_csrf" in fresh.cookies


def test_weak_passwords_rejected(integration, outbox):
    assert client().post("/auth/signup", json={"email": "c@example.org", "password": "short"}).status_code == 400
    assert client().post("/auth/signup", json={"email": "c@example.org", "password": "c@example.org"}).status_code == 400


def test_login_throttled_after_repeated_failures(integration, outbox):
    c = client()
    signed_up_user(c, outbox, "dee@example.org")
    attacker = client()
    for _ in range(5):
        assert attacker.post("/auth/login", json={"email": "dee@example.org", "password": "guess guess 1"}).status_code == 401
    r = attacker.post("/auth/login", json={"email": "dee@example.org", "password": PASSWORD})
    assert r.status_code == 429  # even the right password is refused while throttled


def test_json_only(integration):
    r = client().post("/auth/login", data={"email": "x@example.org", "password": "y"})
    assert r.status_code == 415


def test_logout_revokes_session(integration, outbox):
    c = client()
    signed_up_user(c, outbox)
    assert c.post("/auth/logout", json={}).status_code == 403  # CSRF token required
    assert c.post("/auth/logout", json={}, headers=csrf(c)).status_code == 200
    assert c.get("/auth/me").status_code == 401


def test_password_reset_signs_out_everywhere(integration, outbox):
    c = client()
    signed_up_user(c, outbox, "eve@example.org")
    assert client().post("/auth/password/forgot", json={"email": "nobody@example.org"}).status_code == 200  # no leak
    assert client().post("/auth/password/forgot", json={"email": "eve@example.org"}).status_code == 200
    token = token_from(outbox[-1])
    r = client().post("/auth/password/reset", json={"token": token, "password": "short"})
    assert r.status_code == 400 and "characters" in r.json()["detail"]  # weak password rejected...

    new_password = "a brand new passphrase"
    r = client().post("/auth/password/reset", json={"token": token, "password": new_password})
    assert r.status_code == 200  # ...without burning the single-use link
    assert client().post("/auth/password/reset", json={"token": token, "password": new_password}).status_code == 400
    assert c.get("/auth/me").status_code == 401  # old session revoked
    assert client().post("/auth/login", json={"email": "eve@example.org", "password": PASSWORD}).status_code == 401
    assert client().post("/auth/login", json={"email": "eve@example.org", "password": new_password}).status_code == 200


# ---------- access control on the data API ----------

def test_routes_require_sign_in_and_csrf(integration, outbox, queued):
    assert client().post("/search", json={"topic": "quantum batteries"}).status_code == 401
    c = client()
    signed_up_user(c, outbox)
    assert c.post("/search", json={"topic": "quantum batteries"}).status_code == 403  # no CSRF header
    r = c.post("/search", json={"topic": "quantum batteries"}, headers=csrf(c))
    assert r.status_code == 202 and queued


def test_users_only_see_their_own_jobs(integration, outbox, queued, monkeypatch):
    monkeypatch.setenv("API_KEY", "admin-key-for-tests")
    alice, bob = client(), client()
    signed_up_user(alice, outbox, "alice@example.org")
    signed_up_user(bob, outbox, "bob@example.org")
    job_id = alice.post("/search", json={"topic": "quantum batteries"}, headers=csrf(alice)).json()["job_id"]

    assert alice.get(f"/jobs/{job_id}").status_code == 200
    assert bob.get(f"/jobs/{job_id}").status_code == 404  # not 403: ids can't be probed
    assert bob.get(f"/jobs/{job_id}/results").status_code == 404
    assert [j["job_id"] for j in alice.get("/jobs").json()["jobs"]] == [job_id]
    assert bob.get("/jobs").json()["jobs"] == []
    assert client().get(f"/jobs/{job_id}", headers={"X-API-Key": "admin-key-for-tests"}).status_code == 200
    assert client().get(f"/jobs/{job_id}", headers={"X-API-Key": "wrong"}).status_code == 401


def test_daily_search_quota(integration, outbox, queued, monkeypatch):
    monkeypatch.setenv("SEARCH_QUOTA_PER_DAY", "2")
    c = client()
    signed_up_user(c, outbox)
    for _ in range(2):
        assert c.post("/search", json={"topic": "quantum batteries"}, headers=csrf(c)).status_code == 202
    assert c.post("/search", json={"topic": "quantum batteries"}, headers=csrf(c)).status_code == 429


def test_downloads_only_for_datasets_in_own_searches(integration, outbox, queued, monkeypatch):
    from db import SessionLocal
    from models import Dataset, Mention

    monkeypatch.setattr(api, "preview_one", lambda session, dataset_id, owner_id=None: {"dataset_id": dataset_id, "ok": True, "owner": owner_id})
    alice, bob = client(), client()
    a = signed_up_user(alice, outbox, "alice@example.org")
    signed_up_user(bob, outbox, "bob@example.org")
    job_id = alice.post("/search", json={"topic": "quantum batteries"}, headers=csrf(alice)).json()["job_id"]
    with SessionLocal() as db:
        ds = Dataset(canonical_key="nasa", name="NASA battery", aliases=[], status="PUBLIC", source="kaggle")
        db.add(ds)
        db.flush()
        db.add(Mention(job_id=job_id, dataset_id=ds.id, paper_title="p"))
        db.commit()
        ds_id = ds.id

    assert alice.post("/downloads/preview", json={"dataset_ids": [ds_id]}, headers=csrf(alice)).json()["previews"][0] == {"dataset_id": ds_id, "ok": True, "owner": a["id"]}
    assert bob.post("/downloads/preview", json={"dataset_ids": [ds_id]}, headers=csrf(bob)).json()["previews"][0]["error"] == "unknown dataset"


# ---------- OAuth ----------

def fake_provider(monkeypatch, identity: Identity):
    monkeypatch.setattr(auth_routes, "enabled_providers", lambda: ["google", "github", "orcid"])

    async def fetch(provider, request):
        return identity

    async def redirect(provider, request, redirect_uri):
        from fastapi.responses import RedirectResponse

        return RedirectResponse(f"https://{provider}.example/authorize", status_code=302)

    monkeypatch.setattr(auth_routes, "fetch_identity", fetch)
    monkeypatch.setattr(auth_routes, "redirect_to_provider", redirect)


def test_oauth_sign_in_creates_then_reuses_account(integration, monkeypatch):
    fake_provider(monkeypatch, Identity("google", "g-123", "Gina@Gmail.com", True, "Gina"))
    c = client()
    r = c.get("/auth/oauth/google/callback?code=x&state=y", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "http://localhost:3000/"
    me = c.get("/auth/me").json()["user"]
    assert me["email"] == "gina@gmail.com" and me["providers"] == ["google"] and not me["has_password"]

    again = client()
    again.get("/auth/oauth/google/callback?code=x&state=y", follow_redirects=False)
    assert again.get("/auth/me").json()["user"]["id"] == me["id"]


def test_oauth_merges_only_into_verified_email_and_defuses_preregistration(integration, outbox, monkeypatch):
    # An attacker pre-registers the victim's address with a password they know (never verified).
    client().post("/auth/signup", json={"email": "victim@gmail.com", "password": "attacker knows this"})
    fake_provider(monkeypatch, Identity("google", "g-victim", "victim@gmail.com", True, "Victim"))
    c = client()
    c.get("/auth/oauth/google/callback?code=x&state=y", follow_redirects=False)
    me = c.get("/auth/me").json()["user"]
    assert me["email"] == "victim@gmail.com" and not me["has_password"]  # attacker's password removed
    assert client().post("/auth/login", json={"email": "victim@gmail.com", "password": "attacker knows this"}).status_code == 401


def test_oauth_unverified_email_never_merges(integration, outbox, monkeypatch):
    signed_up_user(client(), outbox, "sam@example.org")
    fake_provider(monkeypatch, Identity("github", "gh-1", "sam@example.org", False, "sam"))
    c = client()
    c.get("/auth/oauth/github/callback?code=x&state=y", follow_redirects=False)
    me = c.get("/auth/me").json()["user"]
    assert me["email"] is None and me["providers"] == ["github"]  # a separate account


def test_link_provider_to_signed_in_account_and_unlink_rules(integration, outbox, monkeypatch):
    fake_provider(monkeypatch, Identity("orcid", "0000-0002-1825-0097", None, False, "Ana Researcher"))
    c = client()
    user = signed_up_user(c, outbox)
    assert c.get("/auth/oauth/orcid/start?mode=link", follow_redirects=False).status_code == 400  # must use POST first
    assert c.post("/auth/oauth/orcid/link", json={}).status_code == 403  # CSRF
    start = c.post("/auth/oauth/orcid/link", json={}, headers=csrf(c)).json()["start"]
    assert c.get(start, follow_redirects=False).status_code == 302
    r = c.get("/auth/oauth/orcid/callback?code=x&state=y", follow_redirects=False)
    assert r.headers["location"] == "http://localhost:3000/settings?linked=orcid"
    me = c.get("/auth/me").json()["user"]
    assert me["id"] == user["id"] and me["providers"] == ["orcid"]

    # A different person can't link the same ORCID to their account.
    other = client()
    signed_up_user(other, outbox, "other@example.org")
    other_start = other.post("/auth/oauth/orcid/link", json={}, headers=csrf(other)).json()["start"]
    other.get(other_start, follow_redirects=False)
    r = other.get("/auth/oauth/orcid/callback?code=x&state=y", follow_redirects=False)
    assert r.headers["location"].endswith("/login?error=already_linked")

    # Unlinking is fine while a password exists; an OAuth-only account can't remove its last method.
    assert c.delete("/auth/oauth/orcid", headers=csrf(c)).json()["user"]["providers"] == []
    fake_provider(monkeypatch, Identity("google", "g-solo", "solo@gmail.com", True, "Solo"))
    solo = client()
    solo.get("/auth/oauth/google/callback?code=x&state=y", follow_redirects=False)
    assert solo.delete("/auth/oauth/google", headers=csrf(solo)).status_code == 409


def test_oauth_failure_redirects_with_error(integration, monkeypatch):
    fake_provider(monkeypatch, Identity("google", "g", None, False, None))

    async def boom(provider, request):
        raise RuntimeError("state mismatch")

    monkeypatch.setattr(auth_routes, "fetch_identity", boom)
    r = client().get("/auth/oauth/google/callback?code=x&state=forged", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/login?error=oauth_failed")
    assert "rdd_session" not in r.cookies


def test_unconfigured_provider_is_404(integration):
    assert client().get("/auth/oauth/google/start", follow_redirects=False).status_code == 404
    assert client().get("/auth/providers").json() == {"password": True, "oauth": []}
