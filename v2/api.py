"""v1 API. POST /search returns a job id immediately; poll GET /jobs/{id} or
stream GET /jobs/{id}/events (SSE).

Auth: if API_KEY is set, every route except /health requires an `X-API-Key`
header with that value. If unset the API is open (local dev) and says so at startup.

    docker compose up --build
"""

import hmac
import json
import os
import time
import uuid

from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from db import SessionLocal
from download_service import cancel, confirm_one, max_bytes, preview_one
from downloaders import DOWNLOADERS
from models import Dataset, DownloadRequest, Job, JobPaper, Mention
from tasks import run_download, run_job

API_KEY = os.environ.get("API_KEY")


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if API_KEY and not (x_api_key and hmac.compare_digest(x_api_key, API_KEY)):
        raise HTTPException(401, "missing or invalid X-API-Key")


app = FastAPI(title="Research Data Discovery Agent (v1)")
if not API_KEY:
    print("[api] WARNING: API_KEY is not set; the API is unauthenticated (fine for local dev only).")

protected = [Depends(require_api_key)]


class SearchRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=500)
    limit: int = Field(default=20, ge=1, le=50)


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/search", status_code=202, dependencies=protected)
def search(req: SearchRequest) -> dict:
    job_id = str(uuid.uuid4())
    with SessionLocal() as session:
        session.add(Job(id=job_id, topic=req.topic, paper_limit=req.limit))
        session.commit()
    run_job.delay(job_id)
    return {"job_id": job_id, "status_url": f"/jobs/{job_id}"}


def _job_view(job: Job) -> dict:
    return {
        "job_id": job.id,
        "topic": job.topic,
        "status": job.status,
        "papers_total": job.papers_total,
        "papers_done": job.papers_done,
        "papers_failed": job.papers_failed,
        "error": job.error,
        "queries": job.queries or [],
    }


def _load_job(job_id: str) -> Job:
    with SessionLocal() as session:
        job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job


@app.get("/jobs/{job_id}", dependencies=protected)
def job_status(job_id: str) -> dict:
    return _job_view(_load_job(job_id))


@app.get("/jobs/{job_id}/events", dependencies=protected)
def job_events(job_id: str) -> StreamingResponse:
    """Server-sent events: one message whenever progress changes, until the job ends."""
    _load_job(job_id)  # 404 before the stream starts

    def stream():
        last = None
        while True:
            view = _job_view(_load_job(job_id))
            if view != last:
                yield f"data: {json.dumps(view)}\n\n"
                last = view
            if view["status"] in ("completed", "failed"):
                return
            time.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/jobs/{job_id}/papers", dependencies=protected)
def job_papers(job_id: str) -> dict:
    """Every paper found for the job, in discovery order, and what came of it."""
    job = _load_job(job_id)
    with SessionLocal() as session:
        rows = session.execute(
            select(JobPaper).where(JobPaper.job_id == job_id).order_by(JobPaper.position)
        ).scalars().all()
    papers = [
        {
            "title": r.title,
            "authors": r.authors,
            "year": r.year,
            "venue": r.venue,
            "doi": r.doi,
            "url": r.url,
            "found_by": r.found_by,
            "abstract": r.abstract,
            "status": r.status,
            "text_used": r.text_used,
            "datasets": r.dataset_names,
            "error": r.error,
        }
        for r in rows
    ]
    return {**_job_view(job), "papers": papers}


@app.get("/jobs/{job_id}/results", dependencies=protected)
def job_results(job_id: str) -> dict:
    job = _load_job(job_id)
    with SessionLocal() as session:
        rows = session.execute(
            select(Dataset, Mention).join(Mention, Mention.dataset_id == Dataset.id).where(Mention.job_id == job_id)
        ).all()

    # Rows that resolved to the same link are one dataset to the user ("NASA battery
    # datasets" and "NASA B0005 and B0006 battery datasets"): group them, keeping
    # the other names as aliases. Unresolved rows (no URL) stay separate.
    datasets: dict[object, dict] = {}
    for dataset, mention in rows:
        key = dataset.url or dataset.id
        existing = datasets.get(key)
        if existing is not None and dataset.name != existing["name"] and dataset.name not in existing["aliases"]:
            existing["aliases"] = [*existing["aliases"], dataset.name]
        entry = datasets.setdefault(
            key,
            {
                "dataset_id": dataset.id,
                "name": dataset.name,
                "downloadable": dataset.status == "PUBLIC" and dataset.source in DOWNLOADERS,
                "aliases": dataset.aliases,
                "status": dataset.status,
                "source": dataset.source,
                "url": dataset.url,
                "papers": [],
            },
        )
        entry["papers"].append(
            {
                "title": mention.paper_title,
                "doi": mention.paper_doi,
                "year": mention.paper_year,
                "quote": mention.quote,
                "contact": mention.contact,
            }
        )
    return {**_job_view(job), "datasets": list(datasets.values())}



# ---------- v2: permissioned downloads ----------
# Flow: POST /downloads/preview (metadata only) -> user reviews -> POST /downloads/confirm
# (explicit, lists the exact request ids, must acknowledge terms) -> worker downloads.

class PreviewRequest(BaseModel):
    dataset_ids: list[int] = Field(min_length=1, max_length=10)


class ConfirmRequest(BaseModel):
    request_ids: list[str] = Field(min_length=1, max_length=10)
    acknowledge_terms: bool = False


@app.post("/downloads/preview", dependencies=protected)
def downloads_preview(req: PreviewRequest) -> dict:
    """Never downloads dataset contents: only asks the source for file lists, sizes and license."""
    with SessionLocal() as session:
        return {"previews": [preview_one(session, dataset_id) for dataset_id in req.dataset_ids]}


@app.post("/downloads/confirm", dependencies=protected)
def downloads_confirm(req: ConfirmRequest) -> dict:
    if not req.acknowledge_terms:
        raise HTTPException(400, "acknowledge_terms must be true: confirm you reviewed the previews, licenses and terms")
    results = []
    with SessionLocal() as session:
        for request_id in req.request_ids:
            result = confirm_one(session, request_id)
            results.append(result)
            if result.get("status") == "confirmed":
                run_download.delay(request_id)  # only reached after an explicit confirmation
    return {"results": results}


def _download_view(row: DownloadRequest) -> dict:
    return {
        "request_id": row.id,
        "dataset_id": row.dataset_id,
        "name": row.preview.get("name"),
        "status": row.status,
        "bytes_downloaded": row.bytes_downloaded,
        "total_bytes": row.total_bytes,
        "path": row.path,
        "location": _host_location(row.path),
        "error": row.error,
    }


def _host_location(path: str | None) -> str | None:
    """The API/worker run in containers and see /data/downloads/..., which is the
    host's downloads folder (a bind mount). Show the path in host terms."""
    root = os.environ.get("DOWNLOAD_DIR")
    if not path or not root or not path.startswith(root):
        return path
    label = os.environ.get("DOWNLOAD_HOST_LABEL", "the downloads folder")
    return f"{label}{path[len(root):]}"


@app.get("/downloads", dependencies=protected)
def downloads_list() -> dict:
    with SessionLocal() as session:
        rows = session.execute(select(DownloadRequest).order_by(DownloadRequest.created_at.desc()).limit(50)).scalars()
        return {"downloads": [_download_view(r) for r in rows], "limit_bytes": max_bytes()}


@app.get("/downloads/{request_id}", dependencies=protected)
def downloads_status(request_id: str) -> dict:
    with SessionLocal() as session:
        row = session.get(DownloadRequest, request_id)
        if row is None:
            raise HTTPException(404, "download request not found")
        return _download_view(row)


@app.post("/downloads/{request_id}/cancel", dependencies=protected)
def downloads_cancel(request_id: str) -> dict:
    with SessionLocal() as session:
        if not cancel(session, request_id):
            raise HTTPException(409, "only previewed or confirmed (not yet running) requests can be cancelled")
    return {"request_id": request_id, "status": "cancelled"}


# The selection UI: static files, no secrets in them (the user types the API key
# into the page). CSP blocks anything but same-origin scripts/styles.
UI_DIR = Path(__file__).parent / "ui"
UI_HEADERS = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'", "X-Content-Type-Options": "nosniff"}


@app.get("/ui", include_in_schema=False)
def ui_page() -> FileResponse:
    return FileResponse(UI_DIR / "index.html", headers=UI_HEADERS)


@app.get("/ui/style.css", include_in_schema=False)
def ui_style() -> FileResponse:
    return FileResponse(UI_DIR / "style.css", media_type="text/css", headers=UI_HEADERS)


@app.get("/ui/app.js", include_in_schema=False)
def ui_script() -> FileResponse:
    return FileResponse(UI_DIR / "app.js", media_type="application/javascript", headers=UI_HEADERS)
