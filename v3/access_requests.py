"""Access-request drafts for restricted (or unfound) datasets.

Privacy rules this module keeps:
  * Drafts are written here from a fixed template, never by an LLM or any
    other outside service: the user's name, affiliation and purpose stay on
    this server.
  * Nothing here sends email. A draft leaves the site only when the user
    opens it in their own mail client (client-side) or copies it.
  * Every draft belongs to one user; others get 404.
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from db import SessionLocal
from models import AccessRequest, Dataset, Job, Mention
from security import Principal, require_user

router = APIRouter(tags=["access requests"])

STATUSES = ("draft", "opened", "sent")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _own_job(db, job_id: str, principal: Principal) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.user_id != principal.user_id:
        raise HTTPException(404, "search not found")
    return job


def _papers_for(db, job_id: str, dataset_id: int) -> list[Mention]:
    return db.execute(
        select(Mention).where(Mention.job_id == job_id, Mention.dataset_id == dataset_id).order_by(Mention.id)
    ).scalars().all()


def _contacts_view(mention: Mention) -> dict:
    """Contact leads stored for the paper when it was processed."""
    contact = mention.contact or {}
    emails = contact.get("emails")
    if emails is None:  # rows processed before structured emails existed
        emails = [{"email": m, "corresponding": False, "where": "paper text"}
                  for m in contact.get("other_contact_methods", []) if "@" in m and not m.startswith("mentions:")]
    return {
        "paper_title": mention.paper_title,
        "paper_doi": mention.paper_doi,
        "paper_year": mention.paper_year,
        "quote": mention.quote,
        "emails": emails,
        "authors": [a.get("name") for a in contact.get("authors", []) if a.get("name")],
        "access_phrases": contact.get("access_phrases", []),
    }


@router.get("/jobs/{job_id}/datasets/{dataset_id}/contacts")
def dataset_contacts(job_id: str, dataset_id: int, principal: Principal = Depends(require_user)) -> dict:
    """Who could be asked for this dataset: one entry per paper (in this search)
    that used it, with the email addresses printed in that paper."""
    with SessionLocal() as db:
        _own_job(db, job_id, principal)
        dataset = db.get(Dataset, dataset_id)
        mentions = _papers_for(db, job_id, dataset_id)
        if dataset is None or not mentions:
            raise HTTPException(404, "dataset not found in this search")
        return {
            "dataset": {"id": dataset.id, "name": dataset.name, "status": dataset.status, "url": dataset.url},
            "papers": [_contacts_view(m) for m in mentions],
        }


class DraftRequest(BaseModel):
    job_id: str = Field(max_length=36)
    dataset_id: int
    paper_doi: str | None = Field(default=None, max_length=255)  # which paper to cite; default: the first
    to_email: EmailStr | None = None
    sender_name: str = Field(min_length=1, max_length=120)
    affiliation: str | None = Field(default=None, max_length=200)
    purpose: str = Field(min_length=10, max_length=1500)


def compose(dataset_name: str, paper_title: str | None, paper_year: int | None, dataset_url: str | None,
            sender_name: str, affiliation: str | None, purpose: str) -> tuple[str, str]:
    """(subject, body) from a fixed template. Plain text, editable afterwards."""
    cited = f'"{paper_title}"' + (f" ({paper_year})" if paper_year else "") if paper_title else "your paper"
    intro = f"I am {sender_name}" + (f", {affiliation}" if affiliation else "") + "."
    lines = [
        "Dear authors,",
        "",
        f"{intro} I read {cited}, which uses {dataset_name}.",
        "",
        purpose.strip(),
        "",
        f"Would it be possible to get access to {dataset_name}? I would use it only for the research described "
        "above, cite your paper in any resulting work, and am happy to sign a data use agreement if one is required.",
    ]
    if dataset_url:
        lines += ["", f"For reference, this is where I found it described: {dataset_url}"]
    lines += ["", "Thank you for your time.", "", "Best regards,", sender_name] + ([affiliation] if affiliation else [])
    return f"Request for access to {dataset_name}", "\n".join(lines)


def _view(r: AccessRequest) -> dict:
    return {
        "id": r.id,
        "job_id": r.job_id,
        "dataset_id": r.dataset_id,
        "dataset_name": r.dataset_name,
        "paper_title": r.paper_title,
        "paper_doi": r.paper_doi,
        "to_email": r.to_email,
        "subject": r.subject,
        "body": r.body,
        "status": r.status,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
        "sent_at": r.sent_at.isoformat() if r.sent_at else None,
    }


@router.post("/access-requests", status_code=201)
def create_draft(req: DraftRequest, principal: Principal = Depends(require_user)) -> dict:
    with SessionLocal() as db:
        _own_job(db, req.job_id, principal)
        dataset = db.get(Dataset, req.dataset_id)
        mentions = _papers_for(db, req.job_id, req.dataset_id)
        if dataset is None or not mentions:
            raise HTTPException(404, "dataset not found in this search")
        paper = next((m for m in mentions if req.paper_doi and m.paper_doi == req.paper_doi), mentions[0])
        subject, body = compose(dataset.name, paper.paper_title, paper.paper_year, dataset.url,
                                req.sender_name, req.affiliation, req.purpose)
        row = AccessRequest(
            id=str(uuid.uuid4()), user_id=principal.user_id, job_id=req.job_id, dataset_id=dataset.id,
            dataset_name=dataset.name, paper_title=paper.paper_title, paper_doi=paper.paper_doi,
            to_email=str(req.to_email).lower() if req.to_email else None, subject=subject, body=body,
        )
        db.add(row)
        db.commit()
        return _view(row)


def _own_request(db, request_id: str, principal: Principal) -> AccessRequest:
    row = db.get(AccessRequest, request_id)
    if row is None or row.user_id != principal.user_id:
        raise HTTPException(404, "draft not found")
    return row


@router.get("/access-requests")
def list_drafts(principal: Principal = Depends(require_user)) -> dict:
    with SessionLocal() as db:
        rows = db.execute(
            select(AccessRequest).where(AccessRequest.user_id == principal.user_id).order_by(AccessRequest.updated_at.desc())
        ).scalars().all()
        return {"requests": [_view(r) for r in rows]}


@router.get("/access-requests/{request_id}")
def get_draft(request_id: str, principal: Principal = Depends(require_user)) -> dict:
    with SessionLocal() as db:
        return _view(_own_request(db, request_id, principal))


class DraftUpdate(BaseModel):
    to_email: EmailStr | None = None
    subject: str | None = Field(default=None, min_length=1, max_length=300)
    body: str | None = Field(default=None, min_length=1, max_length=10000)
    status: str | None = None


@router.post("/access-requests/{request_id}")
def update_draft(request_id: str, req: DraftUpdate, principal: Principal = Depends(require_user)) -> dict:
    with SessionLocal() as db:
        row = _own_request(db, request_id, principal)
        changes = req.model_dump(exclude_unset=True)
        if "status" in changes:
            if changes["status"] not in STATUSES:
                raise HTTPException(400, f"status must be one of {', '.join(STATUSES)}")
            row.status = changes["status"]
            row.sent_at = _now() if row.status == "sent" else None
        if "to_email" in changes:
            row.to_email = str(changes["to_email"]).lower() if changes["to_email"] else None
        if "subject" in changes:
            row.subject = changes["subject"]
        if "body" in changes:
            row.body = changes["body"]
        row.updated_at = _now()
        db.commit()
        return _view(row)


@router.delete("/access-requests/{request_id}")
def delete_draft(request_id: str, principal: Principal = Depends(require_user)) -> dict:
    with SessionLocal() as db:
        db.delete(_own_request(db, request_id, principal))
        db.commit()
    return {"status": "deleted"}
