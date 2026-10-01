from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Job(Base):
    """One user search. Progress counters are updated atomically by workers."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    topic: Mapped[str] = mapped_column(Text)
    paper_limit: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|discovering|processing|completed|failed
    papers_total: Mapped[int] = mapped_column(Integer, default=0)
    papers_done: Mapped[int] = mapped_column(Integer, default=0)  # includes failed
    papers_failed: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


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


class FulltextCache(Base):
    """Selected passages per DOI. Empty passages cache 'no readable full text'
    so closed papers aren't re-fetched every job (callers apply a shorter TTL)."""

    __tablename__ = "fulltext_cache"

    doi: Mapped[str] = mapped_column(String(255), primary_key=True)
    passages: Mapped[str] = mapped_column(Text, default="")
    pdf_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DiscoveryCache(Base):
    """Paper-search results per (topic, limit), so repeat searches skip the
    rate-limited scholarly APIs."""

    __tablename__ = "discovery_cache"

    query_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    papers: Mapped[list] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExtractionCache(Base):
    """LLM extraction results keyed by a hash of the input text."""

    __tablename__ = "extraction_cache"

    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    mentions: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
