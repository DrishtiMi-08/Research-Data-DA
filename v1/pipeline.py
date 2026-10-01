"""v1 CLI (no database, no workers): topic -> papers -> datasets extracted from
abstract + full text, deduplicated -> resolved links. The Docker stack is the
real backend; this is for quick local checks.

    python pipeline.py "your research topic" [num_papers]
"""

import sys

from dedup import collapse_mentions
from discover_papers import discover_papers
from extract_datasets import ExtractionParseError, extract_datasets
from fulltext import fetch_fulltext
from llm import AllProvidersUnavailableError
from resolve_dataset import resolve_dataset
from sections import select_relevant_passages


def _extract_all_mentions(paper: dict) -> tuple[list[dict], str]:
    """Abstract + (when an open-access PDF is reachable) full-text passages,
    merged so each dataset is only resolved once per paper."""
    mentions = []
    if paper["text"]:
        mentions += extract_datasets(paper["text"])
    fulltext, _pdf_url = fetch_fulltext(paper["doi"])
    passages = select_relevant_passages(fulltext) if fulltext else ""
    if passages:
        mentions += extract_datasets(passages)
    context = "\n\n".join(t for t in (paper["text"], passages) if t)
    return collapse_mentions(mentions), context


def run_pipeline(topic: str, limit: int = 10) -> list[dict]:
    """One resolution result per (paper, canonical dataset). A failure on one
    paper or dataset is logged and skipped so the rest of the run completes."""
    results = []
    for paper in discover_papers(topic, limit):
        try:
            mentions, context = _extract_all_mentions(paper)
        except AllProvidersUnavailableError:
            print("[pipeline] all LLM providers unavailable, stopping early.")
            break
        except ExtractionParseError as e:
            print(f"[pipeline] unparseable LLM output for {paper['title']!r}: {e}")
            continue
        except Exception as e:
            print(f"[pipeline] extraction failed for {paper['title']!r}: {e}")
            continue

        if not mentions:
            print(f"[pipeline] no datasets found in: {paper['title']!r}")
            continue

        paper_ctx = {**paper, "text": context}
        for mention in mentions:
            quote = mention["quotes"][0] if mention["quotes"] else ""
            try:
                results.append(
                    resolve_dataset(
                        mention["name"], paper_ctx, quote,
                        url=mention["url"], access_note=mention["access_note"],
                        aliases=mention["aliases"],
                    )
                )
            except Exception as e:
                print(f"[pipeline] resolution failed for {mention['name']!r}: {e}")
    return results


def print_report(results: list[dict]) -> None:
    if not results:
        print("\nNo datasets were extracted from any paper.")
        return
    print(f"\n{'STATUS':<11}{'DATASET':<40}{'SOURCE PAPER':<50}LINK")
    for r in results:
        print(
            f"{r['status']:<11}{r['dataset_name'][:38]:<40}"
            f"{(r['paper']['title'] or '')[:48]:<50}{r.get('url') or '-'}"
        )


if __name__ == "__main__":
    topic = sys.argv[1] if len(sys.argv) > 1 else "quantum machine learning EV battery"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    print_report(run_pipeline(topic, n))
