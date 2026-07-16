"""
rag/embedder.py
===============
Singleton wrapper around SentenceTransformer so the model is loaded
only once per process.
"""

from __future__ import annotations
from sentence_transformers import SentenceTransformer

_MODEL_NAME = "all-MiniLM-L6-v2"
_embedder: SentenceTransformer | None = None


def get_embedder() -> SentenceTransformer:
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer(_MODEL_NAME)
    return _embedder


def embed_query(text: str) -> list[float]:
    """Return a normalised embedding vector for a single query string."""
    import numpy as np
    vec = get_embedder().encode([text], normalize_embeddings=True)
    return vec[0].tolist()
