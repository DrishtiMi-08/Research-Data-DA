"""Score the pipeline against the user's ground-truth papers.

    python benchmark/run_benchmark.py [--limit 30] [--no-expand]

Reports: paper recall (how many of the known papers were found, split by
whether they are indexed at all), dataset recall (NASA / CALCE / MIT), and
how many of the returned papers are judged relevant by the embedding reranker.
Runs against the code directly (no Docker/DB needed), so it is cheap to rerun
after every change.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from discover_papers import discover_papers_with_queries  # noqa: E402

HERE = Path(__file__).resolve().parent
TRUTH = json.loads((HERE / "papers.json").read_text(encoding="utf-8"))
# Papers kept only for the dataset half (not expected to match the topic) are not search targets.
TRUTH["papers"] = [p for p in TRUTH["papers"] if p.get("search_target", True)]


def norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def paper_matches(found: dict, truth: dict) -> bool:
    if truth.get("doi") and found.get("doi") and norm(found["doi"]) == norm(truth["doi"]):
        return True
    return norm(found.get("title")) == norm(truth["title"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--no-expand", action="store_true", help="plain topic search, no reranking/expansion")
    ap.add_argument("--topic", default=TRUTH["topic"])
    ap.add_argument("--ai", action="store_true", help="LLM query expansion (sends the topic to Gemini/Groq)")
    ap.add_argument("--dump", help="write every scored candidate to this JSON file (for offline ranking experiments)")
    args = ap.parse_args()

    t0 = time.time()
    trace: list[dict] = []
    papers, queries = discover_papers_with_queries(args.topic, args.limit, expand=not args.no_expand, use_llm=args.ai, trace=trace)
    elapsed = time.time() - t0
    if args.dump:
        Path(args.dump).write_text(json.dumps({"topic": args.topic, "candidates": trace}, ensure_ascii=False), encoding="utf-8")

    # Where were the missed papers lost: never retrieved, or retrieved and ranked out?
    ranked = sorted(trace, key=lambda p: p.get("relevance") or 0, reverse=True)
    print("diagnosis (all candidates):")
    for truth in TRUTH["papers"]:
        i = next((i for i, p in enumerate(ranked) if paper_matches(p, truth)), None)
        if i is None:
            print(f"  never retrieved        {truth['title'][:70]}")
        else:
            p = ranked[i]
            print(f"  candidate #{i + 1:<4} rel {p.get('relevance')}  via {p.get('source', '?')}/{p.get('found_by', '')[:30]}  {truth['title'][:50]}")
    print(f"  candidates from: { {s: sum(p.get('source') == s for p in trace) for s in ('Semantic Scholar', 'OpenAlex', 'CORE', None)} }\n")

    print(f"topic: {args.topic!r}\nqueries: {queries}\nreturned {len(papers)} papers in {elapsed:.0f}s\n")
    hits = []
    for truth in TRUTH["papers"]:
        idx = next((i for i, p in enumerate(papers) if paper_matches(p, truth)), None)
        hits.append(idx)
        mark = f"FOUND at #{idx + 1}" if idx is not None else ("missed (not indexed)" if not truth["indexed"] else "MISSED")
        print(f"  {mark:<22} {truth['title'][:70]}")

    indexed = [t for t in TRUTH["papers"] if t["indexed"]]
    found_indexed = sum(1 for t, h in zip(TRUTH["papers"], hits) if t["indexed"] and h is not None)
    print(f"\npaper recall (indexed papers): {found_indexed}/{len(indexed)}")
    print(f"paper recall (all):            {sum(h is not None for h in hits)}/{len(TRUTH['papers'])}")

    print("\nreturned papers:")
    for i, p in enumerate(papers, 1):
        score = p.get("relevance")
        flag = "*" if any(paper_matches(p, t) for t in TRUTH["papers"]) else " "
        print(f" {flag}{i:>2}. [{p.get('year')}] {'' if score is None else f'{score:.2f} '}{(p.get('title') or '')[:80]}")


if __name__ == "__main__":
    main()
