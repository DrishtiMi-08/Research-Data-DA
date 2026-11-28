"""Relevance scoring with sentence embeddings (no LLM, no API, runs on CPU).

A paper's title + abstract and the user's project description are embedded
with the same model; cosine similarity is the relevance score. Deterministic,
free, and the same on every run, unlike asking an LLM to judge relevance.
"""

import os
import threading

import numpy as np

MODEL_NAME = os.environ.get("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
_model = None
_lock = threading.Lock()


def limit_threads() -> int:
    """Give each worker process a fair share of the CPU instead of one torch
    thread per core in *every* process (4 workers x 14 threads on 14 cores
    just fight). TORCH_THREADS overrides; default: cores // WORKER_CONCURRENCY."""
    import torch

    share = max(1, (os.cpu_count() or 1) // max(1, int(os.environ.get("WORKER_CONCURRENCY", "4"))))
    n = int(os.environ.get("TORCH_THREADS", share))
    torch.set_num_threads(n)
    return n


def _get_model():
    global _model
    with _lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer

            _model = SentenceTransformer(MODEL_NAME, device="cpu")
        return _model


def embed(texts: list[str]) -> np.ndarray:
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)
    return _get_model().encode(texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False)


def paper_text(paper: dict) -> str:
    return f"{paper.get('title') or ''}. {(paper.get('text') or '')[:2000]}"


def score_papers(topic: str, papers: list[dict]) -> list[float]:
    """Cosine similarity of each paper to the topic, in [−1, 1] (practically 0–1)."""
    if not papers:
        return []
    vectors = embed([topic, *[paper_text(p) for p in papers]])
    return (vectors[1:] @ vectors[0]).tolist()


# Second stage: a cross-encoder reads query and paper *together*, which judges
# relevance far better than comparing two separate embeddings, but is too slow
# for every candidate, so it only reorders the best few hundred.
RERANK_MODEL = os.environ.get("RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
_reranker = None


def _get_reranker():
    global _reranker
    with _lock:
        if _reranker is None:
            from sentence_transformers import CrossEncoder

            _reranker = CrossEncoder(RERANK_MODEL, device="cpu")
        return _reranker


def rerank_scores(queries: list[str], papers: list[dict]) -> list[float]:
    """For each paper, its best cross-encoder score over `queries` (the topic
    and its facets: a paper only has to match one part of a broad project).
    Raw model scores: only their order is meaningful."""
    if not papers or not queries:
        return []
    model = _get_reranker()
    texts = [paper_text(p) for p in papers]
    per_query = [model.predict([(q, t) for t in texts], batch_size=32, show_progress_bar=False) for q in queries]
    return np.max(np.stack(per_query), axis=0).tolist()
