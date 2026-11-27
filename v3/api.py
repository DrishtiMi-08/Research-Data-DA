"""v3 API. POST /search returns a job id immediately; poll GET /jobs/{id} or
stream GET /jobs/{id}/events (SSE).

Who can call what:
  * Signed-in users (session cookie + X-CSRF-Token on changes) see only their
    own searches, uploads and downloads.
  * The admin X-API-Key (scripts, smoke tests) sees everything.
  * /health, /auth/* sign-in routes and the static UI are public.

    docker compose up --build
"""

import json
import os
import secrets
import time
import uuid

from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import exists, select
from starlette.middleware.sessions import SessionMiddleware

import mailer
from access_requests import router as access_router
from auth_routes import oauth_router, router as auth_router
from data_deletion import delete_job
from db import SessionLocal
from discover_papers import lookup_paper
from download_service import cancel, confirm_one, max_bytes, preview_one
from downloaders import DOWNLOADERS
from fulltext import guess_pdf_metadata, read_pdf_file
from models import Dataset, DownloadRequest, Job, JobPaper, Mention
from security import Principal, consume_search_quota, get_principal
from tasks import add_paper_to_job, run_download, run_job

app = FastAPI(title="Research Data Discovery (v3)")

# Short-lived signed cookie that carries OAuth state/nonce between the redirect
# to the provider and the callback. Not the login session.
_oauth_secret = os.environ.get("SESSION_SECRET")
if not _oauth_secret:
    _oauth_secret = secrets.token_urlsafe(32)
    print("[api] SESSION_SECRET not set: using a random one (OAuth sign-ins in flight break on restart).")
app.add_middleware(
    SessionMiddleware, secret_key=_oauth_secret, session_cookie="rdd_oauth", max_age=600, same_site="lax",
    https_only=os.environ.get("COOKIE_SECURE", "false").lower() == "true",
)
_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
if _origins:  # only needed when the frontend is served from another origin
    app.add_middleware(
        CORSMiddleware, allow_origins=_origins, allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type", "X-CSRF-Token"],
    )
app.include_router(auth_router)
app.include_router(oauth_router)
app.include_router(access_router)
mailer.check_config()  # refuse to start in production without a real email sender


@app.middleware("http")
async def no_store(request, call_next):
    """API answers contain private data: tell browsers and any proxy in between
    not to keep copies (back/forward cache, shared caches)."""
    response = await call_next(request)
    if not request.url.path.startswith("/ui"):
        response.headers["Cache-Control"] = "no-store"
    return response

class SearchRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=500)
    limit: int = Field(default=20, ge=1, le=50)
    known_papers: list[str] = Field(default_factory=list, max_length=20)  # DOIs, doi.org URLs or titles
    # Opt-in: send the topic to the LLM provider (Gemini/Groq) to write extra search queries.
    ai_query_expansion: bool = False


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/search", status_code=202)
def search(req: SearchRequest, principal: Principal = Depends(get_principal)) -> dict:
    if not principal.is_admin:
        consume_search_quota(principal.user_id)
    job_id = str(uuid.uuid4())
    with SessionLocal() as session:
        session.add(Job(id=job_id, user_id=principal.user_id, topic=req.topic, paper_limit=req.limit,
                        ai_query_expansion=req.ai_query_expansion,
                        known_papers=[k.strip()[:300] for k in req.known_papers if k.strip()] or None))
        session.commit()
    run_job.delay(job_id)
    return {"job_id": job_id, "status_url": f"/jobs/{job_id}"}


class AddPaperRequest(BaseModel):
    reference: str = Field(min_length=5, max_length=300)  # DOI, doi.org URL, or exact title


@app.post("/jobs/{job_id}/papers", status_code=202)
def job_add_paper(job_id: str, req: AddPaperRequest, principal: Principal = Depends(get_principal)) -> dict:
    """Add a paper the user already knows about; it is processed like any other."""
    _load_job(job_id, principal)
    paper = lookup_paper(req.reference)
    if paper is None:
        raise HTTPException(404, "no paper matched that DOI or title")
    paper["found_by"] = "added by user"
    paper.pop("_refs", None)
    paper_id = add_paper_to_job(job_id, paper)
    return {"paper_id": paper_id, "title": paper["title"], "doi": paper.get("doi")}


MAX_UPLOAD_BYTES = 15 * 1024 * 1024
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "./uploads"))


@app.post("/jobs/{job_id}/uploads", status_code=202)
async def job_upload_pdf(job_id: str, file: UploadFile, principal: Principal = Depends(get_principal)) -> dict:
    """Upload a paper's PDF (e.g. one a publisher blocks us from fetching).
    Datasets are extracted from its full text; the DOI/title are guessed from
    the first page and can be corrected later."""
    _load_job(job_id, principal)
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"PDF larger than {MAX_UPLOAD_BYTES // 2**20} MB")
    if not content.startswith(b"%PDF"):
        raise HTTPException(400, "not a PDF file")

    dest_dir = UPLOAD_DIR / job_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{uuid.uuid4()}.pdf"  # our own name: the client's file name is untrusted
    path.write_bytes(content)

    try:
        text = read_pdf_file(str(path))
    except Exception as e:
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"could not read the PDF: {e}")
    if not text.strip():
        path.unlink(missing_ok=True)
        raise HTTPException(400, "the PDF has no extractable text (scanned image?)")

    meta = guess_pdf_metadata(text)
    paper = lookup_paper(meta["doi"]) if meta["doi"] else None
    if paper is None:
        paper = {"title": meta["title"] or (file.filename or "uploaded PDF")[:200], "authors": [], "year": None,
                 "doi": meta["doi"], "text": "", "url": None, "venue": None}
    paper.pop("_refs", None)
    paper.update({"found_by": "uploaded PDF", "local_pdf": str(path)})
    paper_id = add_paper_to_job(job_id, paper)
    return {"paper_id": paper_id, "title": paper["title"], "doi": paper.get("doi"), "pages_text_chars": len(text)}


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


def _load_job(job_id: str, principal: Principal | None = None) -> Job:
    """Fetch a job the caller may see. Someone else's job answers 404, not 403,
    so job ids can't be probed. principal=None is for internal re-reads only."""
    with SessionLocal() as session:
        job = session.get(Job, job_id)
    if job is None or (principal is not None and not principal.is_admin and job.user_id != principal.user_id):
        raise HTTPException(404, "job not found")
    return job


@app.get("/jobs")
def jobs_list(principal: Principal = Depends(get_principal)) -> dict:
    """The caller's searches, newest first."""
    with SessionLocal() as session:
        query = select(Job).order_by(Job.created_at.desc()).limit(100)
        if not principal.is_admin:
            query = query.where(Job.user_id == principal.user_id)
        return {"jobs": [{**_job_view(j), "created_at": j.created_at.isoformat()} for j in session.execute(query).scalars()]}


@app.get("/jobs/{job_id}")
def job_status(job_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return _job_view(_load_job(job_id, principal))


@app.delete("/jobs/{job_id}")
def job_delete(job_id: str, principal: Principal = Depends(get_principal)) -> dict:
    """Delete a search: its papers, dataset mentions and uploaded PDFs."""
    _load_job(job_id, principal)
    with SessionLocal() as session:
        delete_job(session, job_id)
    return {"status": "deleted"}


@app.get("/jobs/{job_id}/events")
def job_events(job_id: str, principal: Principal = Depends(get_principal)) -> StreamingResponse:
    """Server-sent events: one message whenever progress changes, until the job ends."""
    _load_job(job_id, principal)  # 404 before the stream starts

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


@app.get("/jobs/{job_id}/papers")
def job_papers(job_id: str, principal: Principal = Depends(get_principal)) -> dict:
    """Every paper found for the job, in discovery order, and what came of it."""
    job = _load_job(job_id, principal)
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
            "relevance": r.relevance,
            "abstract": r.abstract,
            "status": r.status,
            "text_used": r.text_used,
            "datasets": r.dataset_names,
            "error": r.error,
        }
        for r in rows
    ]
    return {**_job_view(job), "papers": papers}


@app.get("/jobs/{job_id}/results")
def job_results(job_id: str, principal: Principal = Depends(get_principal)) -> dict:
    job = _load_job(job_id, principal)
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


def _dataset_visible(session, dataset_id: int, principal: Principal) -> bool:
    """Users may download only datasets that appeared in their own searches."""
    if principal.is_admin:
        return True
    return session.execute(
        select(exists().where(Mention.dataset_id == dataset_id, Mention.job_id == Job.id, Job.user_id == principal.user_id))
    ).scalar()


@app.post("/downloads/preview")
def downloads_preview(req: PreviewRequest, principal: Principal = Depends(get_principal)) -> dict:
    """Never downloads dataset contents: only asks the source for file lists, sizes and license."""
    with SessionLocal() as session:
        previews = [
            preview_one(session, dataset_id, owner_id=principal.user_id)
            if _dataset_visible(session, dataset_id, principal)
            else {"dataset_id": dataset_id, "error": "unknown dataset"}
            for dataset_id in req.dataset_ids
        ]
        return {"previews": previews}


@app.post("/downloads/confirm")
def downloads_confirm(req: ConfirmRequest, principal: Principal = Depends(get_principal)) -> dict:
    if not req.acknowledge_terms:
        raise HTTPException(400, "acknowledge_terms must be true: confirm you reviewed the previews, licenses and terms")
    results = []
    with SessionLocal() as session:
        for request_id in req.request_ids:
            result = confirm_one(session, request_id, owner_id=principal.user_id, is_admin=principal.is_admin)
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


@app.get("/downloads")
def downloads_list(principal: Principal = Depends(get_principal)) -> dict:
    with SessionLocal() as session:
        query = select(DownloadRequest).order_by(DownloadRequest.created_at.desc()).limit(50)
        if not principal.is_admin:
            query = query.where(DownloadRequest.user_id == principal.user_id)
        rows = session.execute(query).scalars()
        return {"downloads": [_download_view(r) for r in rows], "limit_bytes": max_bytes()}


@app.get("/downloads/{request_id}")
def downloads_status(request_id: str, principal: Principal = Depends(get_principal)) -> dict:
    with SessionLocal() as session:
        row = session.get(DownloadRequest, request_id)
        if row is None or (not principal.is_admin and row.user_id != principal.user_id):
            raise HTTPException(404, "download request not found")
        return _download_view(row)


@app.post("/downloads/{request_id}/cancel")
def downloads_cancel(request_id: str, principal: Principal = Depends(get_principal)) -> dict:
    with SessionLocal() as session:
        if not cancel(session, request_id, owner_id=principal.user_id, is_admin=principal.is_admin):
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
