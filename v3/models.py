from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    """An account. Signs in with a password, and/or Google/GitHub/ORCID
    (OAuthAccount rows). `email` is NULL for accounts that only use a provider
    that does not share a verified email (ORCID usually)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(String(320), unique=True, nullable=True)  # stored lowercase
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)  # argon2id; NULL = no password sign-in
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OAuthAccount(Base):
    """A sign-in identity at an external provider, linked to one user."""

    __tablename__ = "oauth_accounts"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_oauth_provider_subject"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(20))  # google | github | orcid
    subject: Mapped[str] = mapped_column(String(255))  # the provider's stable user id
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EmailToken(Base):
    """Single-use email verification / password reset token. Only a SHA-256 of
    the token is stored, so a database leak can't be used to take over accounts."""

    __tablename__ = "email_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # verify | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Job(Base):
    """One user search. Progress counters are updated atomically by workers."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)  # NULL = admin/script job
    topic: Mapped[str] = mapped_column(Text)
    paper_limit: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|discovering|processing|completed|failed
    papers_total: Mapped[int] = mapped_column(Integer, default=0)
    papers_done: Mapped[int] = mapped_column(Integer, default=0)  # includes failed
    papers_failed: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    queries: Mapped[list | None] = mapped_column(JSONB, nullable=True)  # search steps actually taken
    known_papers: Mapped[list | None] = mapped_column(JSONB, nullable=True)  # DOIs/titles the user supplied
    ai_query_expansion: Mapped[bool] = mapped_column(Boolean, default=False)  # user opted in to sending the topic to the LLM
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class JobPaper(Base):
    """A paper found for a job, in discovery order, with what happened to it."""

    __tablename__ = "job_papers"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    authors: Mapped[list] = mapped_column(JSONB, default=list)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    venue: Mapped[str | None] = mapped_column(Text, nullable=True)
    found_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    relevance: Mapped[float | None] = mapped_column(Float, nullable=True)  # embedding similarity to the topic
    local_pdf: Mapped[str | None] = mapped_column(Text, nullable=True)  # path of a user-uploaded PDF
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|done|failed
    text_used: Mapped[str | None] = mapped_column(String(20), nullable=True)  # full text|abstract|none
    dataset_names: Mapped[list] = mapped_column(JSONB, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Dataset(Base):
    """Canonical dataset registry: one row per real-world dataset across all
    papers and jobs, resolved once and reused (cross-paper dedup + cache)."""

    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(primary_key=True)
    canonical_key: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    acronym: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    name: Mapped[str] = mapped_column(Text)
    aliases: Mapped[list] = mapped_column(JSONB, default=list)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)  # PUBLIC|RESTRICTED|NOT_FOUND
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Mention(Base):
    """A dataset mention in a specific paper, for a specific job."""

    __tablename__ = "mentions"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    paper_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    paper_doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    paper_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Contact leads for THIS paper (Crossref authors, emails/phrases in its text);
    # only populated when the dataset isn't PUBLIC. Stage 7 reads this.
    contact: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class DownloadRequest(Base):
    """One user-approved download of one dataset. `status` walks
    previewed -> confirmed -> running -> completed|failed (or cancelled).
    Nothing is fetched before `confirmed_at` is set by an explicit user action."""

    __tablename__ = "download_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)  # NULL = admin
    status: Mapped[str] = mapped_column(String(20), default="previewed")
    preview: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bytes_downloaded: Mapped[int] = mapped_column(BigInteger, default=0)
    total_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    path: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AccessRequest(Base):
    """A draft email asking a paper's authors for a restricted dataset.
    Private to its owner. The server never sends it: the user opens it in their
    own mail client and sends it themselves, then may mark it as sent."""

    __tablename__ = "access_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    dataset_name: Mapped[str] = mapped_column(Text)
    paper_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    paper_doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    to_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | opened | sent
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FulltextCache(Base):
    """Selected passages per DOI. Empty passages cache 'no readable full text'
    so closed papers aren't re-fetched every job (callers apply a shorter TTL)."""

    __tablename__ = "fulltext_cache"

    doi: Mapped[str] = mapped_column(String(255), primary_key=True)
    passages: Mapped[str] = mapped_column(Text, default="")
    front_matter: Mapped[str | None] = mapped_column(Text, nullable=True)  # first page: authors, emails
    pdf_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DiscoveryCache(Base):
    """Paper-search results per (topic, limit), so repeat searches skip the
    rate-limited scholarly APIs."""

    __tablename__ = "discovery_cache"

    query_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    papers: Mapped[dict] = mapped_column(JSONB)  # {"papers": [...], "queries": [...]}
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExtractionCache(Base):
    """LLM extraction results keyed by a hash of the input text."""

    __tablename__ = "extraction_cache"

    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    mentions: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
