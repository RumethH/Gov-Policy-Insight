"""Export the local ChromaDB index to static files the serverless backend can ship.

Run after `python backend/core/ingestion.py` whenever the PDFs in data/ change:

    python scripts/export_index.py

Writes to backend/index/:
  - embeddings.npy  float32, L2-normalised, one row per chunk
  - chunks.json     [{id, text, source (basename only), page}]
  - manifest.json   embedding model, dimensions, chunk count, SHA-256 of both files

Only the fields the RAG chain needs are kept. Other PDF metadata (authors, sensitivity
labels, absolute local paths) is dropped so it never ships with the deployment.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.core.vectorstore import EMBEDDING_MODEL  # noqa: E402

OUT_DIR = ROOT / "backend" / "index"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    import chromadb

    persist_dir = os.getenv("CHROMA_DB_PATH", str(ROOT / "chroma_db"))
    client = chromadb.PersistentClient(path=persist_dir)
    collection = client.get_collection("langchain")
    data = collection.get(include=["embeddings", "documents", "metadatas"])

    # Sort by id so re-exports of an unchanged index are byte-identical.
    order = sorted(range(len(data["ids"])), key=lambda i: data["ids"][i])

    vectors = np.asarray([data["embeddings"][i] for i in order], dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise SystemExit("Found a zero-length embedding; re-run ingestion.")
    vectors = vectors / norms

    chunks = []
    for i in order:
        meta = data["metadatas"][i] or {}
        chunks.append({
            "id": data["ids"][i],
            "text": data["documents"][i],
            "source": os.path.basename(str(meta.get("source", "Unknown"))),
            "page": meta.get("page", "Unknown"),
        })

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    emb_path = OUT_DIR / "embeddings.npy"
    chunks_path = OUT_DIR / "chunks.json"
    np.save(emb_path, vectors)
    chunks_path.write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8")

    manifest = {
        "embedding_model": EMBEDDING_MODEL,
        "dimensions": int(vectors.shape[1]),
        "chunk_count": len(chunks),
        "sources": sorted({c["source"] for c in chunks}),
        "sha256": {
            "embeddings.npy": _sha256(emb_path),
            "chunks.json": _sha256(chunks_path),
        },
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(f"Exported {len(chunks)} chunks ({vectors.shape[1]} dims) to {OUT_DIR}")
    for source in manifest["sources"]:
        print(f"  - {source}: {sum(c['source'] == source for c in chunks)} chunks")


if __name__ == "__main__":
    main()
