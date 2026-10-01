"""v1: collapse duplicate/alias dataset mentions extracted from one paper
(e.g. "OQMD" and "Open Quantum Materials Database (OQMD)") into one entry
per canonical dataset, before each one is resolved.

Deliberately conservative: only merges on an exact match (after normalizing
away case/punctuation/generic suffix words) or an explicit acronym-in-
parentheses match. A looser similarity-based merge risks the same failure
seen in resolve_dataset's first version (GLUE getting matched to the
unrelated LexGLUE): a wrong merge silently drops a real, distinct dataset,
which is worse than leaving two names unmerged.
"""

import re

ACRONYM_RE = re.compile(r"\(([A-Za-z0-9][A-Za-z0-9\-]{1,9})\)")
GENERIC_SUFFIXES_RE = re.compile(
    r"\b(datasets?|data\s*sets?|databases?|corpora|corpus|benchmarks?|collections?)\b"
)
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


LEADING_ARTICLE_RE = re.compile(r"^\s*(the|a|an)\s+")


def normalize_name(name: str) -> str:
    without_parens = re.sub(r"\([^)]*\)", " ", name)
    no_suffix = GENERIC_SUFFIXES_RE.sub(" ", LEADING_ARTICLE_RE.sub("", without_parens.lower()))
    return NON_ALNUM_RE.sub("", no_suffix).strip()


def extract_acronym(name: str) -> str | None:
    m = ACRONYM_RE.search(name)
    return m.group(1).lower() if m else None


def _same_dataset(key_a: tuple[str, str | None], key_b: tuple[str, str | None]) -> bool:
    norm_a, acro_a = key_a
    norm_b, acro_b = key_b
    return (
        norm_a == norm_b
        or (acro_a is not None and acro_a == norm_b)
        or (acro_b is not None and acro_b == norm_a)
        or (acro_a is not None and acro_a == acro_b)
    )


def collapse_mentions(mentions: list[dict]) -> list[dict]:
    """Merge mentions that are clearly the same dataset under different names.

    Each returned entry: {"name", "aliases", "quotes", "is_novel", "url",
    "access_note"}. `name` is the longest of the merged original names
    (usually the most descriptive/least abbreviated form).
    """
    parent = list(range(len(mentions)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    keys = [(normalize_name(m["name"]), extract_acronym(m["name"])) for m in mentions]
    for i in range(len(mentions)):
        for j in range(i + 1, len(mentions)):
            if _same_dataset(keys[i], keys[j]):
                union(i, j)

    groups: dict[int, list[dict]] = {}
    for i, m in enumerate(mentions):
        groups.setdefault(find(i), []).append(m)

    merged = []
    for group in groups.values():
        names = [m["name"] for m in group]
        canonical = max(names, key=len)
        merged.append(
            {
                "name": canonical,
                "aliases": sorted(set(names) - {canonical}),
                "quotes": [m["quote"] for m in group if m.get("quote")],
                "is_novel": any(m.get("is_novel") for m in group),
                "url": next((m.get("url") for m in group if m.get("url")), None),
                "access_note": next(
                    (m.get("access_note") for m in group if m.get("access_note")), None
                ),
            }
        )
    return merged
