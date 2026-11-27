"""Upload endpoint rules, with the database and worker faked out."""

import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

import api
from security import Principal, get_principal


@pytest.fixture
def client(monkeypatch, tmp_path):
    api.app.dependency_overrides[get_principal] = lambda: Principal(None, True, "api_key")
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(api, "_load_job", lambda job_id, principal=None: object())
    added = []
    monkeypatch.setattr(api, "add_paper_to_job", lambda job_id, paper: (added.append(paper), 42)[1])
    monkeypatch.setattr(api, "lookup_paper", lambda ref: None)
    c = TestClient(api.app)
    c.added = added
    yield c
    api.app.dependency_overrides.clear()


def pdf_bytes(text: str) -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=300, height=300)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_rejects_non_pdf(client):
    r = client.post("/jobs/j1/uploads", files={"file": ("x.pdf", b"<html>", "application/pdf")})
    assert r.status_code == 400 and "not a PDF" in r.json()["detail"]


def test_rejects_oversized(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 10)
    r = client.post("/jobs/j1/uploads", files={"file": ("x.pdf", b"%PDF-1.4 " + b"x" * 50, "application/pdf")})
    assert r.status_code == 413


def test_rejects_pdf_without_text(client):
    r = client.post("/jobs/j1/uploads", files={"file": ("x.pdf", pdf_bytes(""), "application/pdf")})
    assert r.status_code == 400 and "no extractable text" in r.json()["detail"]
    assert not list(api.UPLOAD_DIR.rglob("*.pdf"))  # cleaned up


def test_accepts_text_pdf_and_queues_it(client, monkeypatch):
    monkeypatch.setattr(api, "read_pdf_file", lambda path: "DOI: 10.3390/app15179452\nQuantum-Enhanced Battery Anomaly Detection in Smart Transportation Systems\nbody")
    r = client.post("/jobs/j1/uploads", files={"file": ("../evil.pdf", b"%PDF-1.4 fake", "application/pdf")})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["paper_id"] == 42 and body["doi"] == "10.3390/app15179452"
    paper = client.added[0]
    assert paper["found_by"] == "uploaded PDF" and paper["local_pdf"].endswith(".pdf")
    assert "evil" not in paper["local_pdf"]  # server-chosen file name, never the client's
    assert list(api.UPLOAD_DIR.rglob("*.pdf"))


def test_add_known_paper(client, monkeypatch):
    monkeypatch.setattr(api, "lookup_paper", lambda ref: {"title": "Known", "doi": "10.1/k", "_refs": ["W1"]})
    r = client.post("/jobs/j1/papers", json={"reference": "10.1/k"})
    assert r.status_code == 202 and r.json()["title"] == "Known"
    assert client.added[-1]["found_by"] == "added by user" and "_refs" not in client.added[-1]
    monkeypatch.setattr(api, "lookup_paper", lambda ref: None)
    assert client.post("/jobs/j1/papers", json={"reference": "nothing here"}).status_code == 404
