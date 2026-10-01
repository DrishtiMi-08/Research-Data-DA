"""Celery tasks. run_job fans out one process_paper task per paper, so papers
are handled in parallel by the worker pool instead of one after another."""

import os
from datetime import datetime, timezone

from celery import Celery
from sqlalchemy import update

from db import SessionLocal
from extract_datasets import ExtractionParseError
from llm import AllProvidersUnavailableError
from models import Job, Mention
from registry import (
    discover_cached,
    extract_paper_mentions,
    get_or_create_dataset,
    resolve_once,
)
from resolve_dataset import contact_info

celery_app = Celery("rdd", broker=os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1)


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
        topic, limit = job.topic, job.paper_limit
    _set_job(job_id, status="discovering")
    try:
        with SessionLocal() as session:
            papers = discover_cached(session, topic, limit)
    except Exception as e:
        _set_job(job_id, status="failed", error=f"paper discovery failed: {e}",
                 finished_at=datetime.now(timezone.utc))
        return

    if not papers:
        _set_job(job_id, status="completed", finished_at=datetime.now(timezone.utc))
        return
    _set_job(job_id, status="processing", papers_total=len(papers))  # before dispatch, so counters can't race it
    for paper in papers:
        process_paper.delay(job_id, paper)


@celery_app.task(name="process_paper", bind=True, max_retries=3)
def process_paper(self, job_id: str, paper: dict) -> None:
    try:
        with SessionLocal() as session:
            mentions, context = extract_paper_mentions(session, paper)
            paper_ctx = {**paper, "text": context}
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
    except AllProvidersUnavailableError as e:
        # Every LLM is at its budget/quota right now: wait and try again.
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=30 * (self.request.retries + 1))
        _finish_paper(job_id, failed=True)
    except ExtractionParseError as e:
        print(f"[tasks] unparseable LLM output for {paper.get('title')!r}: {e}")
        _finish_paper(job_id, failed=True)
    except Exception as e:
        print(f"[tasks] paper failed: {paper.get('title')!r}: {e}")
        _finish_paper(job_id, failed=True)
    else:
        _finish_paper(job_id)
