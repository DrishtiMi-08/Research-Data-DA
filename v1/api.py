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

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from db import SessionLocal
from models import Dataset, Job, Mention
from tasks import run_job

API_KEY = os.environ.get("API_KEY")


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if API_KEY and not (x_api_key and hmac.compare_digest(x_api_key, API_KEY)):
        raise HTTPException(401, "missing or invalid X-API-Key")


app = FastAPI(title="Research Data Discovery Agent (v1)")
if not API_KEY:
    print("[api] WARNING: API_KEY is not set; the API is unauthenticated (fine for local dev only).")

protected = [Depends(require_api_key)]


class SearchRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=300)
    limit: int = Field(default=10, ge=1, le=25)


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


@app.get("/jobs/{job_id}/results", dependencies=protected)
def job_results(job_id: str) -> dict:
    job = _load_job(job_id)
    with SessionLocal() as session:
        rows = session.execute(
            select(Dataset, Mention).join(Mention, Mention.dataset_id == Dataset.id).where(Mention.job_id == job_id)
        ).all()

    datasets: dict[int, dict] = {}
    for dataset, mention in rows:
        entry = datasets.setdefault(
            dataset.id,
            {
                "name": dataset.name,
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
