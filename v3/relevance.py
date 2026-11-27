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
