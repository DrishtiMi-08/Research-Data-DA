"""Deleting a user's data: one search, or the whole account.

Removes database rows *and* the files on disk (uploaded PDFs, downloaded
datasets). Shared, public-paper caches (datasets registry, extraction and
full-text caches) contain no link back to the user and are kept.
"""

import os
import shutil
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from models import AccessRequest, DownloadRequest, EmailToken, Job, JobPaper, Mention, OAuthAccount, User
from security import revoke_all_sessions


def _upload_root() -> Path:
    return Path(os.environ.get("UPLOAD_DIR", "./uploads"))


def _download_root() -> Path:
    return Path(os.environ.get("DOWNLOAD_DIR", "./downloads"))


def _remove_tree(path: Path, root: Path) -> None:
    """Delete a directory, but only if it really is inside `root` (defence
    against a crafted id producing a path like ../..)."""
    resolved = path.resolve()
    if resolved != root.resolve() and root.resolve() in resolved.parents:
        shutil.rmtree(resolved, ignore_errors=True)


def purge_jobs(db: Session, job_ids: list[str]) -> None:
    if not job_ids:
        return
    db.execute(delete(Mention).where(Mention.job_id.in_(job_ids)))
    db.execute(delete(JobPaper).where(JobPaper.job_id.in_(job_ids)))
    db.execute(delete(Job).where(Job.id.in_(job_ids)))
    for job_id in job_ids:
        _remove_tree(_upload_root() / job_id, _upload_root())


def delete_job(db: Session, job_id: str) -> None:
    purge_jobs(db, [job_id])
    db.commit()


def delete_account(db: Session, user_id: int) -> None:
    job_ids = db.execute(select(Job.id).where(Job.user_id == user_id)).scalars().all()
    db.execute(delete(AccessRequest).where(AccessRequest.user_id == user_id))
    purge_jobs(db, list(job_ids))
    db.execute(delete(DownloadRequest).where(DownloadRequest.user_id == user_id))
    db.execute(delete(OAuthAccount).where(OAuthAccount.user_id == user_id))
    db.execute(delete(EmailToken).where(EmailToken.user_id == user_id))
    db.execute(delete(User).where(User.id == user_id))
    db.commit()
    _remove_tree(_download_root() / f"user-{user_id}", _download_root())
    revoke_all_sessions(user_id)
