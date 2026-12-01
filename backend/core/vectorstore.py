"""Read-only vector store backed by the exported index in backend/index/.

Replaces ChromaDB at runtime: the demo corpus is small (a few hundred chunks), so an
exact NumPy dot-product search is instant, needs no writable disk, and keeps the
deployment bundle small. Exposes the same two search methods RAGChain uses.
"""
import hashlib
import json
from pathlib import Path
from typing import Any, List, Optional

import numpy as np
from langchain_core.documents import Document

EMBEDDING_MODEL = "models/gemini-embedding-001"
DEFAULT_INDEX_DIR = Path(__file__).resolve().parent.parent / "index"


class IndexIntegrityError(RuntimeError):
    """The shipped index doesn't match its manifest (tampered, stale or truncated)."""


class NumpyVectorStore:
    def __init__(self, embedding_function: Any, index_dir: Optional[Path] = None):
        self.embedding_function = embedding_function
        self.index_dir = Path(index_dir or DEFAULT_INDEX_DIR)

        manifest = json.loads((self.index_dir / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("embedding_model") != EMBEDDING_MODEL:
            raise IndexIntegrityError(
                f"Index was built with {manifest.get('embedding_model')!r}, "
                f"but queries use {EMBEDDING_MODEL!r}. Re-run ingestion and export."
            )
        for name, expected in manifest.get("sha256", {}).items():
            actual = hashlib.sha256((self.index_dir / name).read_bytes()).hexdigest()
            if actual != expected:
                raise IndexIntegrityError(f"{name} does not match its manifest hash.")

        self._vectors = np.load(self.index_dir / "embeddings.npy", allow_pickle=False)
        self._chunks = json.loads((self.index_dir / "chunks.json").read_text(encoding="utf-8"))
        if self._vectors.shape != (manifest["chunk_count"], manifest["dimensions"]):
            raise IndexIntegrityError("embeddings.npy shape does not match the manifest.")
        if len(self._chunks) != manifest["chunk_count"]:
            raise IndexIntegrityError("chunks.json length does not match the manifest.")

    def __len__(self) -> int:
        return len(self._chunks)

    def similarity_search_by_vector(self, embedding: List[float], k: int = 4) -> List[Document]:
        query = np.asarray(embedding, dtype=np.float32)
        norm = np.linalg.norm(query)
        if norm == 0 or query.shape[0] != self._vectors.shape[1]:
            return []
        scores = self._vectors @ (query / norm)
        k = max(0, min(k, len(self._chunks)))
        top = np.argsort(-scores, kind="stable")[:k]
        return [self._to_document(int(i)) for i in top]

    def similarity_search(self, query: str, k: int = 4) -> List[Document]:
        return self.similarity_search_by_vector(self.embedding_function.embed_query(query), k=k)

    def _to_document(self, i: int) -> Document:
        chunk = self._chunks[i]
        return Document(
            page_content=chunk["text"],
            metadata={"source": chunk["source"], "page": chunk["page"]},
        )
