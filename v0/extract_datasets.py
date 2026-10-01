"""v0 Step 2: abstract -> LLM -> JSON list of dataset names.

The LLM vendor is hidden behind llm.generate_with_fallback, so this module
has no vendor-specific code.
"""

import json

from llm import generate_with_fallback

PROMPT_TEMPLATE = '''You are extracting dataset usage from a research paper abstract.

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
- If no dataset is explicitly named, return an empty JSON array.

For each dataset found, return an object with:
- "name": the dataset name exactly as written in the text
- "quote": the exact sentence or phrase from the abstract that mentions it
- "is_novel": true if this paper appears to introduce the dataset itself, \
false if it's an existing/external dataset being used

Return ONLY a JSON array. No prose, no markdown fences.

Abstract:
"""
{abstract}
"""
'''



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


def extract_datasets(abstract: str) -> list[dict]:
    """Return dataset mentions: [{"name": str, "quote": str, "is_novel": bool}].

    Empty list if the abstract names no datasets, or if the reply can't be
    parsed (a warning is printed so bad extractions stay visible).
    Raises llm.AllProvidersUnavailableError if no LLM provider can answer.
    """
    prompt = PROMPT_TEMPLATE.format(abstract=abstract.strip())
    text = generate_with_fallback(prompt)

    try:
        result = _parse_json_array(text)
    except json.JSONDecodeError:
        print(f"[extract_datasets] WARNING: non-JSON response, returning []: {text!r}")
        return []

    if not isinstance(result, list):
        print(f"[extract_datasets] WARNING: expected JSON array, got: {result!r}")
        return []

    return result
