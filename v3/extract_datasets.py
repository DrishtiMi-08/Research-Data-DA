"""v1: paper text (abstract and/or full-text excerpts) -> LLM -> JSON list of datasets.

The LLM vendor is hidden behind llm.generate_with_fallback, so this module
has no vendor-specific code.
"""

import json
import re

from llm import generate_with_fallback

PROMPT_TEMPLATE = '''You are extracting dataset usage from research paper text (an abstract, and/or excerpts such as the \
data-availability section and dataset-related sentences).

A "dataset" is a specific, named collection of data that the authors trained, \
evaluated, or ran experiments on (e.g. "ImageNet", "MIMIC-III", "the Penn \
Treebank", "SQuAD 2.0").

Rules:
- Only include datasets the paper's OWN experiments actually used. Do not \
include datasets mentioned only as related work, motivation, or another \
paper's baseline, unless this paper also evaluates on them.
- Do not include generic phrases like "a dataset", "our data", "the corpus" \
unless a proper name is given.
- Do not invent or guess a dataset name that is not explicitly stated in the text.
- If the paper introduces a new dataset itself (e.g. "we introduce a new \
dataset called X"), include it and mark is_novel true.
- If the text refers to individual cells, samples or subsets of one dataset by \
ID (e.g. "NASA B0005 and B0006 battery datasets"), report the whole phrase as \
ONE dataset exactly as written, not one entry per ID.
- If no dataset is explicitly named, return an empty JSON array.

For each dataset found, return an object with:
- "name": the dataset name exactly as written in the text
- "quote": the exact sentence or phrase from the text that mentions it
- "is_novel": true if this paper appears to introduce the dataset itself, \
false if it's an existing/external dataset being used
- "url": a URL the text gives for obtaining THIS dataset, else null
- "access_note": how the text says the data can be obtained (e.g. "upon \
request", "public repository", "restricted, data use agreement"), else null

Return ONLY a JSON array. No prose, no markdown fences.

Text:
"""
{text}
"""
'''



class ExtractionParseError(Exception):
    """The LLM replied, but never with a usable JSON array. Raised rather than
    returning [] so callers don't cache or trust a failed extraction as 'none'."""


GENERIC_LEAD_RE = re.compile(r"^(a|an|the|our|this|these|their|its|some|new|own|custom)\s", re.IGNORECASE)


def is_generic_name(name: str) -> bool:
    """True for descriptions rather than names ('a dataset of 706 compounds',
    'our data'): a leading determiner and no capitalised word after it.
    'the Penn Treebank' is kept because 'Penn' is a proper noun."""
    name = name.strip()
    if not name:
        return True
    if GENERIC_LEAD_RE.match(name):
        rest = name.split(None, 1)[1]
        return not any(w[:1].isupper() for w in rest.split())
    return False


def _parse_json_array(text: str):
    """Parse a JSON array from an LLM reply, tolerating markdown fences/prose."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("["), text.rfind("]")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start : end + 1])


def extract_datasets(text: str, attempts: int = 2) -> list[dict]:
    """Return dataset mentions: [{"name", "quote", "is_novel", "url", "access_note"}].

    An empty list means the LLM answered and found no datasets. If the reply is
    unparseable after `attempts` tries, raises ExtractionParseError.
    Raises llm.AllProvidersUnavailableError if no LLM provider can answer.
    """
    prompt = PROMPT_TEMPLATE.format(text=text.strip())
    result = None
    for _ in range(attempts):
        reply = generate_with_fallback(prompt)
        try:
            parsed = _parse_json_array(reply)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            result = parsed
            break
    if result is None:
        raise ExtractionParseError(f"no valid JSON array after {attempts} attempts")

    return [
        m
        for m in result
        if isinstance(m, dict)
        and isinstance(m.get("name"), str)
        and not is_generic_name(m["name"])
    ]

