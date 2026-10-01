"""Slice-1 check: for each paper on a topic, is full text reachable, and does
extraction from full-text passages beat abstract-only?

    python try_fulltext.py "topic" [n]
"""

import sys

from discover_papers import discover_papers
from extract_datasets import extract_datasets
from fulltext import fetch_fulltext
from sections import select_relevant_passages


def names(mentions):
    return sorted({m["name"] for m in mentions})


topic = sys.argv[1] if len(sys.argv) > 1 else "quantum machine learning EV battery"
n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
for p in discover_papers(topic, n):
    text, url = fetch_fulltext(p["doi"])
    print(f"\n{p['year']} | {p['title'][:75]}\n  doi={p['doi']} pdf={url} fulltext_chars={len(text)}")
    abstract_found = names(extract_datasets(p["text"])) if p["text"] else []
    print("  abstract-only :", abstract_found)
    if text:
        passages = select_relevant_passages(text)
        print(f"  passages chars={len(passages)}")
        print("  full-text     :", [(m['name'], m.get('url'), m.get('access_note')) for m in extract_datasets(passages)])
