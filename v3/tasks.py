"""Celery tasks. run_job fans out one process_paper task per paper, so papers
are handled in parallel by the worker pool instead of one after another."""

import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from celery import Celery
from celery.signals import worker_process_init
from sqlalchemy import func, select, update

from db import SessionLocal
from download_service import max_bytes
from downloaders import DownloadError, get_downloader
from downloaders.safety import ensure_disk_space, slug
from extract_datasets import ExtractionParseError
from gate import CONFIRMATION_TTL
from llm import AllProvidersUnavailableError
from models import Dataset, DownloadRequest, Job, JobPaper, Mention
from registry import (
    discover_cached,
    extract_paper_mentions,
    get_or_create_dataset,
    resolve_once,
)
from resolve_dataset import contact_info

celery_app = Celery("rdd", broker=os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
# Loading the two models can take ~1-2 min on a small CPU; Celery's default is to
# declare a new worker process dead if its start-up takes more than 4 s.
celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, worker_proc_alive_timeout=300)


@worker_process_init.connect
def _warm_models(**_):
    """Load the embedding model and reranker when a worker process starts, so
    the first search after a restart doesn't wait for them.

    Runs in the process's main thread on purpose: loading torch models in a
    background thread and then using them from the task's (main) thread gave
    each process two OpenMP thread pools that spin against each other (one
    search ran at 1000%+ CPU for 30+ minutes without finishing)."""
    try:
        from relevance import _get_model, _get_reranker, limit_threads

        limit_threads()
        _get_model()
        if os.environ.get("RERANK", "on").lower() != "off":
            _get_reranker()
        print("[tasks] models loaded")
    except Exception as e:  # the first search will try again
        print(f"[tasks] model warm-up failed: {type(e).__name__} {getattr(e, 'name', '') or ''}")


def _set_job(job_id: str, **values) -> None:
    with SessionLocal() as session:
        session.execute(update(Job).where(Job.id == job_id).values(**values))
        session.commit()


def _finish_paper(job_id: str, failed: bool = False) -> None:
    """Atomically bump progress; whichever worker reaches the total closes the job."""
    with SessionLocal() as session:
        row = session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                papers_done=Job.papers_done + 1,
                papers_failed=Job.papers_failed + (1 if failed else 0),
            )
            .returning(Job.papers_done, Job.papers_total)
        ).one()
        if row.papers_done >= row.papers_total:
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(status="completed", finished_at=datetime.now(timezone.utc))
            )
        session.commit()


@celery_app.task(name="run_job")
def run_job(job_id: str) -> None:
    with SessionLocal() as session:
        job = session.get(Job, job_id)
        topic, limit, known, use_llm = job.topic, job.paper_limit, job.known_papers or [], bool(job.ai_query_expansion)
    _set_job(job_id, status="discovering")
    try:
        with SessionLocal() as session:
            papers, queries = discover_cached(session, topic, limit, known, use_llm=use_llm)
    except Exception as e:
        _set_job(job_id, status="failed", error=f"paper discovery failed: {e}",
                 finished_at=datetime.now(timezone.utc))
        return

    with SessionLocal() as session:
        rows = [
            JobPaper(
                job_id=job_id, position=i, title=p["title"], authors=p.get("authors") or [],
                year=p.get("year"), doi=p.get("doi"), url=p.get("url"), venue=p.get("venue"),
                found_by=p.get("found_by"), relevance=p.get("relevance"),
                abstract=(p.get("text") or "")[:1500] or None,
            )
            for i, p in enumerate(papers)
        ]
        session.add_all(rows)
        session.commit()
        paper_ids = [r.id for r in rows]

    if not papers:
        _set_job(job_id, status="completed", queries=queries, finished_at=datetime.now(timezone.utc))
        return
    # set before dispatch, so progress counters can't race it
    _set_job(job_id, status="processing", papers_total=len(papers), queries=queries)
    for paper_id, paper in zip(paper_ids, papers):
        process_paper.delay(job_id, paper, paper_id)


def add_paper_to_job(job_id: str, paper: dict) -> int:
    """Attach one more paper (user-added or uploaded) to a job and process it.
    Reopens a completed job; papers_total is bumped before dispatch so the
    progress counters stay consistent. Returns the JobPaper id."""
    with SessionLocal() as session:
        position = session.execute(
            select(func.coalesce(func.max(JobPaper.position), -1) + 1).where(JobPaper.job_id == job_id)
        ).scalar_one()
        row = JobPaper(
            job_id=job_id, position=position, title=paper.get("title"), authors=paper.get("authors") or [],
            year=paper.get("year"), doi=paper.get("doi"), url=paper.get("url"), venue=paper.get("venue"),
            found_by=paper.get("found_by"), relevance=paper.get("relevance"), local_pdf=paper.get("local_pdf"),
            abstract=(paper.get("text") or "")[:1500] or None,
        )
        session.add(row)
        session.execute(
            update(Job).where(Job.id == job_id)
            .values(papers_total=Job.papers_total + 1, status="processing", finished_at=None)
        )
        session.commit()
        paper_id = row.id
    process_paper.delay(job_id, paper, paper_id)
    return paper_id


def _set_paper(paper_id: int | None, **values) -> None:
    if paper_id is None:
        return
    with SessionLocal() as session:
        session.execute(update(JobPaper).where(JobPaper.id == paper_id).values(**values))
        session.commit()


# LLM quotas (free tiers) are the usual bottleneck on big searches: keep retrying
# for a few minutes rather than marking the paper failed.
@celery_app.task(name="process_paper", bind=True, max_retries=6)
def process_paper(self, job_id: str, paper: dict, paper_id: int | None = None) -> None:
    try:
        with SessionLocal() as session:
            mentions, context, text_used, front = extract_paper_mentions(session, paper)
            paper_ctx = {**paper, "text": context, "front_matter": front}
            paper_contact = None  # computed lazily, once per paper, only if needed

            for mention in mentions:
                dataset = get_or_create_dataset(session, mention["name"])
                if dataset is None:
                    continue
                quote = mention["quotes"][0] if mention["quotes"] else ""
                row = resolve_once(
                    session, dataset.id, paper_ctx, quote,
                    url=mention["url"], access_note=mention["access_note"],
                )
                if row.status != "PUBLIC" and paper_contact is None:
                    paper_contact = contact_info(paper_ctx)
                session.add(
                    Mention(
                        job_id=job_id,
                        dataset_id=dataset.id,
                        paper_title=paper["title"],
                        paper_doi=paper["doi"],
                        paper_year=paper["year"],
                        quote=quote,
                        contact=paper_contact if row.status != "PUBLIC" else None,
                    )
                )
                session.commit()
        _set_paper(paper_id, status="done", text_used=text_used, dataset_names=[m["name"] for m in mentions])
    except AllProvidersUnavailableError as e:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=20 * (self.request.retries + 1))
        _set_paper(paper_id, status="failed", error="LLM quota exhausted; try again later")
        _finish_paper(job_id, failed=True)
        return
    except ExtractionParseError as e:
        # Logs carry ids only: titles/LLM output can come from a user's unpublished PDF.
        print(f"[tasks] unparseable LLM output for paper {paper_id} in job {job_id}")
        _set_paper(paper_id, status="failed", error="the LLM's answer could not be read")
        _finish_paper(job_id, failed=True)
        return
    except Exception as e:
        print(f"[tasks] paper {paper_id} in job {job_id} failed: {type(e).__name__}")
        _set_paper(paper_id, status="failed", error=f"{type(e).__name__}: {str(e)[:200]}")
        _finish_paper(job_id, failed=True)
        return
    _finish_paper(job_id)

# ---------- v2: permissioned downloads ----------

def _download_root() -> Path:
    return Path(os.environ.get("DOWNLOAD_DIR", "./downloads"))


def _fail_download(request_id: str, error: str) -> None:
    with SessionLocal() as session:
        session.execute(
            update(DownloadRequest)
            .where(DownloadRequest.id == request_id)
            .values(status="failed", error=error, finished_at=datetime.now(timezone.utc))
        )
        session.commit()


@celery_app.task(name="run_download")
def run_download(request_id: str) -> None:
    """Fetch one dataset -- but only if the user confirmed it. The single UPDATE
    below is the gate: it moves confirmed -> running only for a request that is
    confirmed and whose confirmation hasn't gone stale. Anything else is refused
    before any network call to a data source."""
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        claimed = session.execute(
            update(DownloadRequest)
            .where(
                DownloadRequest.id == request_id,
                DownloadRequest.status == "confirmed",
                DownloadRequest.confirmed_at >= now - CONFIRMATION_TTL,
            )
            .values(status="running", started_at=now)
            .returning(DownloadRequest.dataset_id, DownloadRequest.total_bytes, DownloadRequest.user_id)
        ).first()
        session.commit()
        if claimed is None:
            print(f"[download] refused {request_id}: not confirmed (or confirmation expired)")
            return
        dataset = session.get(Dataset, claimed.dataset_id)
        source, url = dataset.source, dataset.url

    dest = None
    try:
        downloader = get_downloader(source)
        ref = downloader.parse_ref(url or "")
        owner = f"user-{claimed.user_id}" if claimed.user_id is not None else "admin"
        dest = _download_root() / owner / source / f"{slug(ref)}-{request_id[:8]}"
        dest.mkdir(parents=True, exist_ok=True)
        ensure_disk_space(dest, claimed.total_bytes)

        last_write = 0.0

        def on_progress(done: int) -> None:
            nonlocal last_write
            if time.monotonic() - last_write < 1.0:
                return
            last_write = time.monotonic()
            with SessionLocal() as s:
                s.execute(update(DownloadRequest).where(DownloadRequest.id == request_id).values(bytes_downloaded=done))
                s.commit()

        downloader.download(ref, dest, on_progress, max_bytes())
        size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
        with SessionLocal() as s:
            s.execute(
                update(DownloadRequest)
                .where(DownloadRequest.id == request_id)
                .values(status="completed", bytes_downloaded=size, total_bytes=size, path=str(dest),
                        finished_at=datetime.now(timezone.utc))  # the estimate becomes the real size
            )
            s.commit()
    except Exception as e:
        if dest is not None:
            shutil.rmtree(dest, ignore_errors=True)  # never leave a partial dataset behind
        _fail_download(request_id, str(e) if isinstance(e, DownloadError) else f"{type(e).__name__}: {e}")

