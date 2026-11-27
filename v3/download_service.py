"""Preview and confirm steps of the download flow (no data is fetched here)."""

import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from downloaders import DownloadError, get_downloader
from downloaders.summary import summarize_files
from gate import PREVIEW_TTL, GateError, check_confirmable
from models import Dataset, DownloadRequest

MAX_FILES_SHOWN = 25


def max_bytes() -> int:
    return int(os.environ.get("MAX_DOWNLOAD_MB", "2048")) * 1024 * 1024


def _now() -> datetime:
    return datetime.now(timezone.utc)


def preview_one(session: Session, dataset_id: int, owner_id: int | None = None) -> dict:
    """Metadata-only preview; creates a `previewed` request owned by owner_id
    (None = admin). Returns an error entry (and no request) if the dataset
    can't be downloaded automatically."""
    dataset = session.get(Dataset, dataset_id)
    if dataset is None:
        return {"dataset_id": dataset_id, "error": "unknown dataset"}
    base = {"dataset_id": dataset.id, "name": dataset.name, "url": dataset.url}
    if dataset.status != "PUBLIC":
        return {**base, "error": f"dataset is {dataset.status}, not PUBLIC; nothing to download automatically"}

    try:
        downloader = get_downloader(dataset.source)
        preview = downloader.preview(downloader.parse_ref(dataset.url or ""))
    except DownloadError as e:
        return {**base, "error": str(e)}

    limit = max_bytes()
    exceeds = preview.total_bytes is not None and preview.total_bytes > limit
    notes = list(preview.notes)
    if preview.total_bytes is None:
        notes.append("Total size is unknown; the size limit is enforced while downloading.")
    if preview.size_is_lower_bound:
        notes.append("Very many files: the size shown is a lower bound.")
    already = session.execute(
        select(DownloadRequest.path)
        .where(DownloadRequest.dataset_id == dataset.id, DownloadRequest.status == "completed",
               DownloadRequest.user_id.is_(None) if owner_id is None else DownloadRequest.user_id == owner_id)
        .limit(1)
    ).scalar()
    if already:
        notes.append(f"Already downloaded once to {already}.")

    summary = summarize_files(preview.files)
    if preview.files and summary["data_file_count"] == 0:
        notes.append(
            "None of the files have a common data-file extension (csv, json, parquet, xlsx, mat, npy, ...). "
            "This may be code or documentation rather than data: check the file types below."
        )
    if not preview.license:
        notes.append("No license was reported by the source: check the dataset page before reusing the data.")

    view = {
        **base,
        "source": preview.source,
        "total_bytes": preview.total_bytes,
        "size_is_lower_bound": preview.size_is_lower_bound,
        "file_count": len(preview.files),
        "files": [{"name": f.name, "size": f.size} for f in preview.files[:MAX_FILES_SHOWN]],
        "summary": summary,
        "license": preview.license,
        "about": {
            "title": preview.title,
            "description": preview.description,
            "owner": preview.owner,
            "updated": preview.updated,
            "stats": preview.stats,
            "tags": preview.tags,
        },
        "notes": notes,
        "exceeds_limit": exceeds,
        "limit_bytes": limit,
    }
    now = _now()
    request = DownloadRequest(
        id=str(uuid.uuid4()),
        dataset_id=dataset.id,
        user_id=owner_id,
        status="previewed",
        preview=view,
        expires_at=now + PREVIEW_TTL,
        total_bytes=preview.total_bytes,
    )
    session.add(request)
    session.commit()
    return {**view, "request_id": request.id, "expires_at": request.expires_at.isoformat()}


def confirm_one(session: Session, request_id: str, owner_id: int | None = None, is_admin: bool = True) -> dict:
    """Move a fresh, reviewed preview to `confirmed`. The UPDATE re-checks the
    state atomically, so a request can't be confirmed twice or after expiry.
    Users can confirm only their own requests (others look unknown)."""
    request = session.get(DownloadRequest, request_id)
    if request is None or (not is_admin and request.user_id != owner_id):
        return {"request_id": request_id, "error": "unknown request"}
    now = _now()
    try:
        check_confirmable(request.status, request.expires_at, request.preview.get("exceeds_limit", False), now)
    except GateError as e:
        return {"request_id": request_id, "error": str(e)}

    updated = session.execute(
        update(DownloadRequest)
        .where(
            DownloadRequest.id == request_id,
            DownloadRequest.status == "previewed",
            DownloadRequest.expires_at >= now,
        )
        .values(status="confirmed", confirmed_at=now)
    ).rowcount
    session.commit()
    if not updated:
        return {"request_id": request_id, "error": "request changed state; refresh and try again"}
    return {"request_id": request_id, "status": "confirmed"}


def cancel(session: Session, request_id: str, owner_id: int | None = None, is_admin: bool = True) -> bool:
    conditions = [DownloadRequest.id == request_id, DownloadRequest.status.in_(("previewed", "confirmed"))]
    if not is_admin:
        conditions.append(DownloadRequest.user_id == owner_id)
    updated = session.execute(
        update(DownloadRequest).where(*conditions).values(status="cancelled", finished_at=_now())
    ).rowcount
    session.commit()
    return bool(updated)
