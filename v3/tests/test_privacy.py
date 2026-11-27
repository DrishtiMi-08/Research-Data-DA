"""Privacy guarantees, against real Postgres + Redis:
drafts are private and never sent, account/search deletion removes everything
(rows and files), API answers are not cacheable, and the AI opt-in is honoured."""

import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import api
import mailer
from db import SessionLocal
from models import AccessRequest, Dataset, DownloadRequest, Job, JobPaper, Mention, OAuthAccount, User
from test_auth import PASSWORD, csrf, signed_up_user


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda to, subject, text: sent.append({"to": to, "subject": subject, "text": text}))
    return sent


@pytest.fixture
def queued(monkeypatch):
    class FakeTask:
        def delay(self, *args):
            pass

    monkeypatch.setattr(api, "run_job", FakeTask())


def client() -> TestClient:
    return TestClient(api.app)


def seed_restricted_dataset(job_id: str) -> int:
    """A finished paper in the job that used a restricted dataset, with the
    contact data the worker stores for non-public datasets."""
    with SessionLocal() as db:
        ds = Dataset(canonical_key=f"calce-{job_id}", name="CALCE battery dataset", aliases=[], status="RESTRICTED", source="re3data",
                     url="https://calce.umd.edu/battery-data")
        db.add(ds)
        db.flush()
        db.add(JobPaper(job_id=job_id, position=0, title="Quantum-Enhanced Battery Anomaly Detection", authors=[], status="done", dataset_names=["CALCE battery dataset"]))
        db.add(Mention(job_id=job_id, dataset_id=ds.id, paper_title="Quantum-Enhanced Battery Anomaly Detection",
                       paper_doi="10.3390/app15179452", paper_year=2025, quote="we also evaluate on the CALCE dataset",
                       contact={"authors": [{"name": "Ruairí de Fréin"}],
                                "emails": [{"email": "ruairi.defrein@tudublin.ie", "corresponding": True, "where": "first page"}],
                                "access_phrases": ["upon request"]}))
        db.commit()
        return ds.id


def new_search(c: TestClient, **extra) -> str:
    r = c.post("/search", json={"topic": "quantum battery anomaly detection", **extra}, headers=csrf(c))
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


DRAFT = {"sender_name": "Alex Researcher", "affiliation": "Example University", "purpose": "I am predicting EV battery health with hybrid quantum ML."}


# ---------- access-request drafts ----------

def test_contacts_and_draft_flow(integration, outbox, queued):
    c = client()
    signed_up_user(c, outbox)
    job_id = new_search(c)
    ds_id = seed_restricted_dataset(job_id)

    contacts = c.get(f"/jobs/{job_id}/datasets/{ds_id}/contacts").json()
    assert contacts["papers"][0]["emails"][0] == {"email": "ruairi.defrein@tudublin.ie", "corresponding": True, "where": "first page"}
    assert contacts["papers"][0]["access_phrases"] == ["upon request"]

    r = c.post("/access-requests", json={"job_id": job_id, "dataset_id": ds_id, "to_email": "Ruairi.DeFrein@tudublin.ie", **DRAFT}, headers=csrf(c))
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["to_email"] == "ruairi.defrein@tudublin.ie" and draft["status"] == "draft"
    assert "Alex Researcher, Example University" in draft["body"] and DRAFT["purpose"] in draft["body"]
    assert "https://calce.umd.edu/battery-data" in draft["body"]

    r = c.post(f"/access-requests/{draft['id']}", json={"subject": "Edited subject", "status": "sent"}, headers=csrf(c))
    assert r.json()["subject"] == "Edited subject" and r.json()["sent_at"]
    assert c.post(f"/access-requests/{draft['id']}", json={"status": "emailed"}, headers=csrf(c)).status_code == 400
    assert [d["id"] for d in c.get("/access-requests").json()["requests"]] == [draft["id"]]


def test_drafts_are_private(integration, outbox, queued):
    alice, bob = client(), client()
    signed_up_user(alice, outbox, "alice@example.org")
    signed_up_user(bob, outbox, "bob@example.org")
    job_id = new_search(alice)
    ds_id = seed_restricted_dataset(job_id)
    draft_id = alice.post("/access-requests", json={"job_id": job_id, "dataset_id": ds_id, **DRAFT}, headers=csrf(alice)).json()["id"]

    assert bob.get(f"/access-requests/{draft_id}").status_code == 404
    assert bob.post(f"/access-requests/{draft_id}", json={"body": "hijacked"}, headers=csrf(bob)).status_code == 404
    assert bob.delete(f"/access-requests/{draft_id}", headers=csrf(bob)).status_code == 404
    assert bob.get("/access-requests").json()["requests"] == []
    assert bob.get(f"/jobs/{job_id}/datasets/{ds_id}/contacts").status_code == 404
    assert bob.post("/access-requests", json={"job_id": job_id, "dataset_id": ds_id, **DRAFT}, headers=csrf(bob)).status_code == 404
    assert alice.get(f"/access-requests/{draft_id}").json()["body"] != "hijacked"


def test_drafts_never_leave_the_server(integration, outbox, queued, monkeypatch):
    """Creating, editing and marking a draft makes no outbound request and sends no email."""
    c = client()
    signed_up_user(c, outbox)
    job_id = new_search(c)
    ds_id = seed_restricted_dataset(job_id)
    emails_before = len(outbox)

    def no_network(*args, **kwargs):
        raise AssertionError(f"unexpected outbound request: {args[:2]}")

    monkeypatch.setattr(requests.Session, "request", no_network)
    monkeypatch.setattr(mailer, "send_email", lambda *a: (_ for _ in ()).throw(AssertionError("draft flow tried to send email")))

    draft = c.post("/access-requests", json={"job_id": job_id, "dataset_id": ds_id, "to_email": "x@uni.edu", **DRAFT}, headers=csrf(c)).json()
    c.post(f"/access-requests/{draft['id']}", json={"body": "edited", "status": "opened"}, headers=csrf(c))
    c.post(f"/access-requests/{draft['id']}", json={"status": "sent"}, headers=csrf(c))
    assert c.get(f"/access-requests/{draft['id']}").json()["status"] == "sent"
    assert len(outbox) == emails_before


def test_admin_key_cannot_read_drafts(integration, monkeypatch):
    monkeypatch.setenv("API_KEY", "admin-key")
    assert client().get("/access-requests", headers={"X-API-Key": "admin-key"}).status_code == 403


# ---------- deletion ----------

def _count(model, *where) -> int:
    with SessionLocal() as db:
        return db.execute(select(func.count()).select_from(model).where(*where)).scalar()


def test_delete_search_removes_rows_and_uploads(integration, outbox, queued, monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    alice, bob = client(), client()
    signed_up_user(alice, outbox, "alice@example.org")
    signed_up_user(bob, outbox, "bob@example.org")
    job_id = new_search(alice)
    ds_id = seed_restricted_dataset(job_id)
    draft_id = alice.post("/access-requests", json={"job_id": job_id, "dataset_id": ds_id, **DRAFT}, headers=csrf(alice)).json()["id"]
    (tmp_path / job_id).mkdir()
    (tmp_path / job_id / "draft.pdf").write_bytes(b"%PDF unpublished")

    assert bob.delete(f"/jobs/{job_id}", headers=csrf(bob)).status_code == 404
    assert alice.delete(f"/jobs/{job_id}", headers=csrf(alice)).status_code == 200
    assert _count(Job, Job.id == job_id) == 0
    assert _count(JobPaper, JobPaper.job_id == job_id) == 0
    assert _count(Mention, Mention.job_id == job_id) == 0
    assert not (tmp_path / job_id).exists()
    # The draft is the user's own text: it survives, detached from the deleted search.
    draft = alice.get(f"/access-requests/{draft_id}").json()
    assert draft["job_id"] is None and draft["dataset_name"] == "CALCE battery dataset"


def test_delete_account_removes_everything(integration, outbox, queued, monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path / "downloads"))
    c = client()
    user = signed_up_user(c, outbox, "leaving@example.org")
    uid = user["id"]
    job_id = new_search(c)
    ds_id = seed_restricted_dataset(job_id)
    c.post("/access-requests", json={"job_id": job_id, "dataset_id": ds_id, **DRAFT}, headers=csrf(c))
    with SessionLocal() as db:
        from datetime import datetime, timedelta, timezone

        db.add(DownloadRequest(id="dl-1", dataset_id=ds_id, user_id=uid, status="completed", preview={},
                               expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
        db.add(OAuthAccount(user_id=uid, provider="orcid", subject="0000-0001"))
        db.commit()
    (tmp_path / "uploads" / job_id).mkdir(parents=True)
    (tmp_path / "uploads" / job_id / "x.pdf").write_bytes(b"%PDF")
    (tmp_path / "downloads" / f"user-{uid}" / "zenodo").mkdir(parents=True)
    (tmp_path / "downloads" / f"user-{uid}" / "zenodo" / "data.csv").write_text("a,b")
    (tmp_path / "downloads" / "user-999").mkdir(parents=True)  # someone else's: must survive

    assert c.post("/auth/account/delete", json={"confirm": "yes", "password": PASSWORD}, headers=csrf(c)).status_code == 400
    assert c.post("/auth/account/delete", json={"confirm": "delete my account", "password": "wrong password"}, headers=csrf(c)).status_code == 403
    r = c.post("/auth/account/delete", json={"confirm": "delete my account", "password": PASSWORD}, headers=csrf(c))
    assert r.status_code == 200

    assert _count(User, User.id == uid) == 0
    assert _count(Job, Job.user_id == uid) == 0
    assert _count(Mention, Mention.job_id == job_id) == 0
    assert _count(JobPaper, JobPaper.job_id == job_id) == 0
    assert _count(AccessRequest, AccessRequest.user_id == uid) == 0
    assert _count(DownloadRequest, DownloadRequest.user_id == uid) == 0
    assert _count(OAuthAccount, OAuthAccount.user_id == uid) == 0
    assert not (tmp_path / "uploads" / job_id).exists()
    assert not (tmp_path / "downloads" / f"user-{uid}").exists()
    assert (tmp_path / "downloads" / "user-999").exists()
    assert c.get("/auth/me").status_code == 401
    assert client().post("/auth/login", json={"email": "leaving@example.org", "password": PASSWORD}).status_code == 401


def test_uploaded_pdf_leaves_nothing_in_shared_caches(integration, monkeypatch):
    import registry
    from models import ExtractionCache, FulltextCache

    sent_to_llm = []
    monkeypatch.setattr(registry, "read_pdf_file", lambda path: "Unpublished draft. We train on our private SECRET-BMS dataset.")
    monkeypatch.setattr(registry, "select_relevant_passages", lambda text: "We train on our private SECRET-BMS dataset.")
    monkeypatch.setattr(registry, "extract_datasets", lambda text: sent_to_llm.append(text) or [])
    with SessionLocal() as db:
        registry.extract_paper_mentions(db, {"text": "", "doi": None, "title": "My unpublished paper", "local_pdf": "/app/uploads/j/x.pdf"})
    assert sent_to_llm == ["We train on our private SECRET-BMS dataset."]
    assert _count(ExtractionCache) == 0
    assert _count(FulltextCache) == 0


# ---------- transport and opt-in ----------

def test_api_answers_are_not_cacheable(integration, outbox):
    c = client()
    signed_up_user(c, outbox)
    assert c.get("/auth/me").headers["cache-control"] == "no-store"
    assert c.get("/jobs").headers["cache-control"] == "no-store"


def test_ai_expansion_is_off_unless_the_user_opts_in(integration, outbox, queued):
    c = client()
    signed_up_user(c, outbox)
    default_job = new_search(c)
    opted_in_job = new_search(c, ai_query_expansion=True)
    with SessionLocal() as db:
        assert db.get(Job, default_job).ai_query_expansion is False
        assert db.get(Job, opted_in_job).ai_query_expansion is True
