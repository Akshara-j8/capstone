"""
rag/ingest.py
=============
Builds a FAISS index from all markdown files in knowledge_base/.
Each document is chunked by section (## heading), embedded with
SentenceTransformers, and stored alongside metadata for citation.

Run once (or whenever policy docs change):
    python rag/ingest.py
"""

import json
import re
import sys
from pathlib import Path

import faiss
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import KNOWLEDGE_BASE_DIR, FAISS_INDEX_DIR
from rag.embedder import get_embedder

CHUNK_META_PATH = FAISS_INDEX_DIR / "chunk_meta.json"
INDEX_PATH = FAISS_INDEX_DIR / "index.faiss"


def _parse_markdown(path: Path) -> list[dict]:
    """Split a markdown file into section chunks keyed by ## heading."""
    text = path.read_text(encoding="utf-8")
    # Split on level-2 headings (## ...)
    parts = re.split(r"\n(?=## )", text)
    chunks = []
    doc_title = path.stem.replace("_", " ").title()
    for part in parts:
        part = part.strip()
        if not part:
            continue
        lines = part.splitlines()
        heading = lines[0].lstrip("#").strip() if lines else "General"
        body = "\n".join(lines[1:]).strip()
        if not body:
            body = heading  # heading-only chunk
        # Extract clause ID if present (e.g. "RF-1", "SP-2")
        clause_match = re.match(r"^([A-Z]{2}-\d+)", heading)
        clause = clause_match.group(1) if clause_match else ""
        chunks.append(
            {
                "source": path.name,
                "doc_title": doc_title,
                "heading": heading,
                "clause": clause,
                "text": f"{heading}\n{body}",
                "body": body,
            }
        )
    return chunks


def build_index() -> None:
    """Embed all policy chunks and write FAISS index + metadata."""
    FAISS_INDEX_DIR.mkdir(parents=True, exist_ok=True)

    md_files = sorted(KNOWLEDGE_BASE_DIR.glob("*.md"))
    if not md_files:
        print(f"[ingest] No markdown files found in {KNOWLEDGE_BASE_DIR}")
        return

    all_chunks: list[dict] = []
    for md_file in md_files:
        chunks = _parse_markdown(md_file)
        all_chunks.extend(chunks)
        print(f"[ingest] {md_file.name}: {len(chunks)} chunks")

    embedder = get_embedder()
    texts = [c["text"] for c in all_chunks]
    print(f"[ingest] Embedding {len(texts)} chunks…")
    vectors = embedder.encode(texts, show_progress_bar=True, normalize_embeddings=True)
    vectors = np.array(vectors, dtype=np.float32)

    dim = vectors.shape[1]
    index = faiss.IndexFlatIP(dim)  # Inner-product (cosine on normalised vecs)
    index.add(vectors)
    faiss.write_index(index, str(INDEX_PATH))

    # Store metadata separately (FAISS doesn't carry it)
    with CHUNK_META_PATH.open("w", encoding="utf-8") as f:
        json.dump(all_chunks, f, indent=2)

    print(f"[ingest] Done. {len(all_chunks)} chunks indexed → {INDEX_PATH}")


if __name__ == "__main__":
    build_index()
