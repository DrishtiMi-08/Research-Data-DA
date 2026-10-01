"""v0 Step 4: topic -> papers -> extracted datasets -> resolved links.

    python pipeline.py "your research topic" [num_papers]
"""

import sys

from discover_papers import discover_papers
from extract_datasets import extract_datasets
from llm import AllProvidersUnavailableError
from resolve_dataset import resolve_dataset


def run_pipeline(topic: str, limit: int = 10) -> list[dict]:
    """Return one resolution result per (paper, dataset) pair.

    A failure on one paper or dataset is logged and skipped so the rest of
    the run still completes.
    """
    results = []
    for paper in discover_papers(topic, limit):
        if not paper["text"]:
            print(f"[pipeline] no abstract, skipping: {paper['title']!r}")
            continue
        try:
            mentions = extract_datasets(paper["text"])
        except AllProvidersUnavailableError:
            print("[pipeline] all LLM providers unavailable, stopping early.")
            break
        except Exception as e:
            print(f"[pipeline] extraction failed for {paper['title']!r}: {e}")
            continue
        for mention in mentions:
            try:
                results.append(
                    resolve_dataset(mention["name"], paper, mention.get("quote", ""))
                )
            except Exception as e:
                print(f"[pipeline] resolution failed for {mention['name']!r}: {e}")
    return results


def print_report(results: list[dict]) -> None:
    if not results:
        print("\nNo datasets were extracted from any abstract.")
        return
    print(f"\n{'STATUS':<11}{'DATASET':<40}{'SOURCE PAPER':<50}LINK")
    for r in results:
        link = r.get("url") or "-"
        print(
            f"{r['status']:<11}{r['dataset_name'][:38]:<40}"
            f"{(r['paper']['title'] or '')[:48]:<50}{link}"
        )


if __name__ == "__main__":
    topic = sys.argv[1] if len(sys.argv) > 1 else "quantum machine learning EV battery"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    print_report(run_pipeline(topic, n))
