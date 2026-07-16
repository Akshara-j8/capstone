"""
rag/retriever.py
================
Retrieves the top-k most relevant policy chunks for a query.
Automatically builds the FAISS index if it hasn't been built yet.

Returns structured Citation objects so every answer can be grounded.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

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


class Citation(BaseModel):
    source: str          # filename  e.g. "refund_policy.md"
    doc_title: str       # e.g. "Refund Policy"
    heading: str         # section heading
    clause: str          # e.g. "RF-3"
    body: str            # the actual policy text
    score: float         # cosine similarity 0-1


def _load() -> tuple[faiss.Index, list[dict]]:
    global _index, _meta
    if _index is not None and _meta is not None:
        return _index, _meta

    if not _INDEX_PATH.exists():
        # Auto-build index on first use
        from rag.ingest import build_index
        build_index()

    _index = faiss.read_index(str(_INDEX_PATH))
    _meta = json.loads(_META_PATH.read_text(encoding="utf-8"))
    return _index, _meta


def retrieve(query: str, k: int = 4) -> list[Citation]:
    """Return the top-k policy chunks most relevant to *query*."""
    index, meta = _load()
    vec = np.array([embed_query(query)], dtype=np.float32)
    scores, indices = index.search(vec, min(k, index.ntotal))

    results: list[Citation] = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0:
            continue
        chunk = meta[idx]
        results.append(
            Citation(
                source=chunk["source"],
                doc_title=chunk["doc_title"],
                heading=chunk["heading"],
                clause=chunk["clause"],
                body=chunk["body"],
                score=float(score),
            )
        )
    return results


def format_citations(citations: list[Citation]) -> str:
    """Return a human-readable citation block for inclusion in responses."""
    lines = ["**Sources:**"]
    for c in citations:
        clause_str = f" § {c.clause}" if c.clause else ""
        lines.append(f"- 📄 *{c.doc_title}*{clause_str} — {c.heading} (relevance: {c.score:.0%})")
    return "\n".join(lines)
