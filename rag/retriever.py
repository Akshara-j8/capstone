"""
rag/retriever.py
================
Retrieves the top-k most relevant policy chunks for a query.
Automatically builds the FAISS index if it hasn't been built yet.

Returns structured Citation objects so every answer can be grounded.

NOTE: The FAISS index uses IndexFlatIP (inner product / cosine similarity)
after L2-normalisation in ingest.py. Scores are already in [0, 1] range.
If the index was built with IndexFlatL2, we convert: similarity = 1 / (1 + dist).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import faiss
import numpy as np
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import FAISS_INDEX_DIR
from rag.embedder import embed_query

_INDEX_PATH = FAISS_INDEX_DIR / "index.faiss"
_META_PATH = FAISS_INDEX_DIR / "chunk_meta.json"

_index: faiss.Index | None = None
_meta: list[dict] | None = None
_is_ip_index: bool = False  # True if inner-product (cosine), False if L2


class Citation(BaseModel):
    source: str          # filename  e.g. "refund_policy.md"
    doc_title: str       # e.g. "Refund Policy"
    heading: str         # section heading
    clause: str          # e.g. "RF-3"
    body: str            # the actual policy text
    score: float         # similarity 0-1 (higher = more relevant)


def _load() -> tuple[faiss.Index, list[dict]]:
    global _index, _meta, _is_ip_index
    if _index is not None and _meta is not None:
        return _index, _meta

    if not _INDEX_PATH.exists():
        # Auto-build index on first use
        from rag.ingest import build_index
        build_index()
        # Reset after rebuild
        _index = None
        _meta = None

    _index = faiss.read_index(str(_INDEX_PATH))
    _meta = json.loads(_META_PATH.read_text(encoding="utf-8"))

    # Detect index type: IndexFlatIP uses inner product (cosine after normalisation)
    # IndexFlatL2 uses squared euclidean distance (needs conversion)
    _is_ip_index = isinstance(_index, faiss.IndexFlatIP)

    return _index, _meta


def _to_similarity(raw_score: float, is_ip: bool) -> float:
    """
    Convert raw FAISS score to a [0, 1] similarity value.
    - Inner product index (after L2 normalisation): score IS cosine similarity, clamp to [0,1]
    - L2 distance index: convert via 1 / (1 + dist), where dist is sqrt of L2 squared distance
    """
    if is_ip:
        # Cosine similarity from inner product, clamp to [0, 1]
        return float(max(0.0, min(1.0, raw_score)))
    else:
        # raw_score is squared L2 distance (always >= 0)
        # Convert to [0, 1]: similarity = 1 / (1 + sqrt(dist_sq))
        dist = float(max(0.0, raw_score)) ** 0.5
        return float(1.0 / (1.0 + dist))


def retrieve(query: str, k: int = 4) -> list[Citation]:
    """Return the top-k policy chunks most relevant to *query*."""
    index, meta = _load()
    vec = np.array([embed_query(query)], dtype=np.float32)

    # Always L2-normalise the query vector for consistent scoring
    faiss.normalize_L2(vec)

    scores, indices = index.search(vec, min(k, index.ntotal))

    results: list[Citation] = []
    for raw_score, idx in zip(scores[0], indices[0]):
        if idx < 0:
            continue
        if idx >= len(meta):
            continue
        chunk = meta[idx]
        similarity = _to_similarity(raw_score, _is_ip_index)

        results.append(
            Citation(
                source=chunk.get("source", ""),
                doc_title=chunk.get("doc_title", ""),
                heading=chunk.get("heading", ""),
                clause=chunk.get("clause", ""),
                body=chunk.get("body", ""),
                score=similarity,
            )
        )
    return results


def format_citations(citations: list[Citation]) -> str:
    """Return a human-readable citation block for inclusion in responses."""
    if not citations:
        return ""
    lines = ["**Sources:**"]
    for c in citations:
        clause_str = f" § {c.clause}" if c.clause else ""
        lines.append(f"- 📄 *{c.doc_title}*{clause_str} — {c.heading} (relevance: {c.score:.0%})")
    return "\n".join(lines)
