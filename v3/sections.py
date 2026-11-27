"""v1: shrink a full paper to the passages that can name datasets, so the LLM
sees a few KB instead of a whole paper."""

import re

DATA_AVAIL_RE = re.compile(
    r"(?im)^\s*(?:\d+[\.\)]?\s*)?(data\s+availability|availability\s+of\s+data|"
    r"data\s+and\s+code\s+availability|code\s+and\s+data\s+availability|"
    r"data\s+access)[^\n]*\n(.{0,1500})",
    re.DOTALL,
)
KEYWORD_RE = re.compile(
    r"(?i)\b(data\s?sets?|corpus|corpora|benchmarks?|database|publicly available|"
    r"open[- ]source data|we collected|repository|zenodo|kaggle|github\.com|"
    r"available (?:at|from|upon)|upon (?:reasonable )?request)\b"
)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
MAX_CHARS = 6000


FRONT_MATTER_CHARS = 3000


def front_matter(fulltext: str) -> str:
    """The start of the paper: title, authors, affiliations and, usually, the
    corresponding author's email. Used for contacts, not sent to the LLM."""
    return (fulltext or "")[:FRONT_MATTER_CHARS]


def select_relevant_passages(fulltext: str) -> str:
    parts = []
    m = DATA_AVAIL_RE.search(fulltext)
    if m:
        parts.append(f"[Data availability section]\n{m.group(1)}{m.group(2).strip()}")

    flat = re.sub(r"\s+", " ", fulltext)
    hits = [s for s in SENTENCE_SPLIT_RE.split(flat) if KEYWORD_RE.search(s)]
    parts.append("[Dataset-related sentences]\n" + "\n".join(hits))

    return "\n\n".join(parts)[:MAX_CHARS]
