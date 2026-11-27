"""Dataset half of the benchmark: run extraction on the user's own PDFs and
check which ground-truth datasets (NASA PCoE / CALCE / MIT) come out.

    python benchmark/dataset_recall.py [folder]

Put the six benchmark PDFs in the folder (default: uploads/benchmark). Each PDF
is matched to a paper in papers.json by the DOI found on its first page, or by
title. Uses the same code path as an upload: full text -> dataset-relevant
passages -> LLM extraction -> generic-name filter -> per-paper dedup.
Needs a working LLM key (Gemini/Groq) in .env; no database.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dedup import collapse_mentions  # noqa: E402
from extract_datasets import extract_datasets  # noqa: E402
from fulltext import guess_pdf_metadata, read_pdf_file  # noqa: E402
from sections import select_relevant_passages  # noqa: E402

HERE = Path(__file__).resolve().parent
TRUTH = json.loads((HERE / "papers.json").read_text(encoding="utf-8"))
ALIASES = {name: [a.lower() for a in aliases] for name, aliases in TRUTH["dataset_aliases"].items()}


def norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def match_paper(meta: dict, text: str) -> dict | None:
    for p in TRUTH["papers"]:
        if p.get("doi") and meta.get("doi") and norm(p["doi"]) == norm(meta["doi"]):
            return p
    head = norm(text[:5000])
    return next((p for p in TRUTH["papers"] if norm(p["title"])[:60] in head), None)


def canonical(extracted_name: str) -> str | None:
    low = extracted_name.lower()
    return next((name for name, aliases in ALIASES.items() if any(a in low for a in aliases)), None)


def main() -> None:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "uploads" / "benchmark"
    pdfs = sorted(folder.glob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"no PDFs in {folder}; put the benchmark papers there")

    expected_total = found_total = false_pos = 0
    seen_papers = set()
    for pdf in pdfs:
        text = read_pdf_file(str(pdf))
        paper = match_paper(guess_pdf_metadata(text), text) if text else None
        if paper is None:
            print(f"?? {pdf.name}: not one of the benchmark papers (or unreadable), skipped")
            continue
        seen_papers.add(paper["key"])
        mentions = collapse_mentions(extract_datasets(select_relevant_passages(text)))
        got = {c for m in mentions if (c := canonical(m["name"]))}
        expected = set(paper["datasets"])
        hit, missed, extra = expected & got, expected - got, got - expected
        expected_total += len(expected)
        found_total += len(hit)
        false_pos += len(extra)
        print(f"\n{paper['title'][:75]}")
        print(f"   expected: {sorted(expected) or 'none'}")
        print(f"   found:    {sorted(hit) or '-'}   missed: {sorted(missed) or '-'}   unexpected: {sorted(extra) or '-'}")
        print(f"   all extracted names: {[m['name'] for m in mentions]}")

    missing = [p["title"][:60] for p in TRUTH["papers"] if p["key"] not in seen_papers]
    print(f"\ndataset recall: {found_total}/{expected_total}   unexpected ground-truth datasets: {false_pos}")
    if missing:
        print("PDFs not provided for:", *missing, sep="\n   ")


if __name__ == "__main__":
    main()
