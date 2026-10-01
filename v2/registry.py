"""Persistence-backed helpers: canonical dataset registry, resolve-once
caching, and extraction / full-text / discovery caches."""

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from dedup import collapse_mentions, extract_acronym, normalize_name
from discover_papers import discover_papers_with_queries
from extract_datasets import PROMPT_TEMPLATE, extract_datasets
from fulltext import fetch_fulltext
from models import Dataset, DiscoveryCache, ExtractionCache, FulltextCache
from resolve_dataset import resolve_dataset
from sections import select_relevant_passages

NOT_FOUND_TTL = timedelta(days=7)      # a miss may be a source we didn't have yet
FULLTEXT_HIT_TTL = timedelta(days=30)
FULLTEXT_MISS_TTL = timedelta(days=1)  # short: a miss may be a transient download failure
DISCOVERY_TTL = timedelta(hours=24)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lookup(session: Session, key: str, acronym: str | None) -> Dataset | None:
    """Same match rules as dedup.collapse_mentions, but against the registry."""
    conditions = [Dataset.canonical_key == key, Dataset.acronym == key]
    if acronym:
        conditions += [Dataset.canonical_key == acronym, Dataset.acronym == acronym]
    return session.execute(select(Dataset).where(or_(*conditions))).scalars().first()


def get_or_create_dataset(session: Session, name: str) -> Dataset | None:
    key = normalize_name(name)
    if not key:
        return None  # name was only generic words, e.g. "the dataset"
    acronym = extract_acronym(name)

    dataset = _lookup(session, key, acronym)
    if dataset is None:
        session.add(Dataset(canonical_key=key, acronym=acronym, name=name, aliases=[]))
        try:
            session.commit()
        except IntegrityError:  # another worker created it first
            session.rollback()
        dataset = _lookup(session, key, acronym)

    if name != dataset.name and name not in dataset.aliases:
        dataset.aliases = [*dataset.aliases, name]
        if dataset.status == "NOT_FOUND":
            dataset.resolved_at = None  # a new spelling may succeed where the old ones failed
        session.commit()
    return dataset


def _needs_resolution(row: Dataset) -> bool:
    if row.resolved_at is None:
        return True
    return row.status == "NOT_FOUND" and _now() - row.resolved_at > NOT_FOUND_TTL


def resolve_once(
    session: Session,
    dataset_id: int,
    paper: dict,
    quote: str,
    url: str | None = None,
    access_note: str | None = None,
) -> Dataset:
    """Resolve a dataset only if it needs it. The row lock makes concurrent
    workers wait for the first resolver instead of duplicating the work."""
    row = session.execute(
        select(Dataset).where(Dataset.id == dataset_id).with_for_update()
    ).scalar_one()
    if _needs_resolution(row):
        try:
            result = resolve_dataset(
                row.name, paper, quote, url=url, access_note=access_note, aliases=row.aliases
            )
        except Exception as e:  # leave unresolved so a later job retries it
            print(f"[registry] resolution failed for {row.name!r}: {e}")
        else:
            row.status = result["status"]
            row.source = result.get("source")
            row.url = result.get("url")
            row.resolution = result
            row.resolved_at = _now()
    session.commit()
    return row


# ---------- caches ----------

def _extract_cached(session: Session, text: str) -> list[dict]:
    # Key on prompt + text: changing the extraction prompt must not keep serving
    # results produced by the old one.
    text_hash = hashlib.sha256((PROMPT_TEMPLATE + "\x00" + text).encode("utf-8")).hexdigest()
    cached = session.get(ExtractionCache, text_hash)
    if cached is not None:
        return cached.mentions
    # extract_datasets raises on an unparseable reply, so a failed extraction
    # is never cached as if it meant "no datasets".
    mentions = extract_datasets(text)
    session.merge(ExtractionCache(text_hash=text_hash, mentions=mentions))
    session.commit()
    return mentions


def get_passages(session: Session, doi: str | None, title: str | None = None) -> str:
    """Dataset-relevant full-text passages for a paper ("" if no OA full text).
    Cached per DOI (or per title for papers without one)."""
    if not doi and not title:
        return ""
    key = doi.lower() if doi else "title:" + hashlib.sha256(title.lower().encode()).hexdigest()[:40]
    row = session.get(FulltextCache, key)
    if row is not None:
        ttl = FULLTEXT_HIT_TTL if row.passages else FULLTEXT_MISS_TTL
        if _now() - row.fetched_at < ttl:
            return row.passages

    fulltext, pdf_url = fetch_fulltext(doi, title)
    passages = select_relevant_passages(fulltext) if fulltext else ""
    session.merge(FulltextCache(doi=key, passages=passages, pdf_url=pdf_url, fetched_at=_now()))
    session.commit()
    return passages


def extract_paper_mentions(session: Session, paper: dict) -> tuple[list[dict], str, str]:
    """Abstract + full-text extraction (all cached), deduplicated per paper.
    Returns (mentions, context, text_used). `context` is what contact/URL scanning
    should read (data-availability sections often carry emails and links);
    text_used is "full text", "abstract" or "none" for display."""
    passages = get_passages(session, paper["doi"], paper.get("title"))
    mentions = []
    if paper["text"]:
        mentions += _extract_cached(session, paper["text"])
    if passages:
        mentions += _extract_cached(session, passages)
    context = "\n\n".join(t for t in (paper["text"], passages) if t)
    text_used = "full text" if passages else ("abstract" if paper["text"] else "none")
    return collapse_mentions(mentions), context, text_used


def discover_cached(session: Session, topic: str, limit: int) -> tuple[list[dict], list[str]]:
    """(papers, search queries used). Cached per topic + limit."""
    key = hashlib.sha256(f"v2|{topic.strip().lower()}|{limit}".encode()).hexdigest()
    row = session.get(DiscoveryCache, key)
    if row is not None and _now() - row.fetched_at < DISCOVERY_TTL:
        return row.papers["papers"], row.papers["queries"]
    papers, queries = discover_papers_with_queries(topic, limit)
    if papers:  # an empty result is more likely a failure than a truth worth caching
        session.merge(DiscoveryCache(query_key=key, papers={"papers": papers, "queries": queries}, fetched_at=_now()))
        session.commit()
    return papers, queries