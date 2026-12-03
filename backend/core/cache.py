import base64
import json
import os
import sqlite3
from typing import Any, Dict, List, Optional

import numpy as np

from backend.core.upstash import UpstashRest, upstash_from_env


def _cosine_similarity(v1: np.ndarray, v2: np.ndarray) -> float:
    return float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2)))


class SemanticCache:
    """SQLite-backed cache for local and Docker runs (needs a writable disk)."""

    def __init__(self, db_path: Optional[str] = None, threshold: float = 0.95):
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        self.db_path = db_path or os.getenv("CACHE_DB_PATH", "cache.sqlite")
        self.threshold = threshold
        self.embeddings = GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001")
        self._init_db()

    def _init_db(self):
        # chroma_db/ isn't in git, so on a fresh clone the folder may not exist yet.
        parent = os.path.dirname(os.path.abspath(self.db_path))
        os.makedirs(parent, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS semantic_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT,
                    query_embedding BLOB,
                    response_json TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def _cosine_similarity(self, v1: np.ndarray, v2: np.ndarray) -> float:
        return _cosine_similarity(v1, v2)

    def get(self, query: str, query_embedding: Optional[List[float]] = None) -> Optional[Dict[str, Any]]:
        if query_embedding is not None:
            query_vec = np.array(query_embedding)
        else:
            query_vec = np.array(self.embeddings.embed_query(query))

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("SELECT query, query_embedding, response_json FROM semantic_cache")
            rows = cursor.fetchall()

            best_match = None
            max_sim = -1.0

            for row_query, row_emb_blob, row_resp in rows:
                row_vec = np.frombuffer(row_emb_blob, dtype=np.float64)
                sim = self._cosine_similarity(query_vec, row_vec)

                if sim > max_sim:
                    max_sim = sim
                    best_match = row_resp

            if max_sim >= self.threshold:
                return json.loads(best_match)
        return None

    def set(self, query: str, response: Dict[str, Any], query_embedding: Optional[List[float]] = None):
        if query_embedding is not None:
            query_vec = np.array(query_embedding, dtype=np.float64)
        else:
            query_vec = np.array(self.embeddings.embed_query(query), dtype=np.float64)

        response_json = json.dumps(response)

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO semantic_cache (query, query_embedding, response_json) VALUES (?, ?, ?)",
                (query, query_vec.tobytes(), response_json)
            )
            conn.commit()


class RedisSemanticCache:
    """Semantic cache in Upstash Redis, for serverless hosts with a read-only disk.

    Talks to Upstash's REST API over httpx (no extra dependency). Keeps the most recent
    `max_entries` answers in one Redis list. Each entry stores a truncated, renormalised
    embedding (gemini-embedding-001 is Matryoshka-trained, so its leading dimensions are a
    valid smaller embedding) as float16, which keeps a full scan to a few hundred KB.

    The cache never sees the raw query text: only its embedding and the redacted answer.
    It needs a precomputed query embedding; without one it is a miss.
    """

    KEY = "chatgpi:semantic_cache:v3"  # bump when redaction rules change

    def __init__(
        self,
        redis: UpstashRest,
        threshold: float = 0.95,
        dims: int = 768,
        max_entries: int = 300,
        ttl_seconds: int = 30 * 24 * 3600,
    ):
        self.redis = redis
        self.threshold = threshold
        self.dims = dims
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds

    def _reduce(self, embedding: List[float]) -> np.ndarray:
        vec = np.asarray(embedding, dtype=np.float32)[: self.dims]
        norm = np.linalg.norm(vec)
        return vec / norm if norm else vec

    def get(self, query: str, query_embedding: Optional[List[float]] = None) -> Optional[Dict[str, Any]]:
        if query_embedding is None:
            return None
        query_vec = self._reduce(query_embedding)
        (entries,) = self.redis.pipeline([["LRANGE", self.KEY, 0, self.max_entries - 1]])

        best, best_sim = None, -1.0
        for raw in entries or []:
            entry = json.loads(raw)
            vec = np.frombuffer(base64.b64decode(entry["e"]), dtype=np.float16).astype(np.float32)
            if vec.shape != query_vec.shape:
                continue
            sim = _cosine_similarity(query_vec, vec)
            if sim > best_sim:
                best, best_sim = entry["r"], sim
        return best if best_sim >= self.threshold else None

    def set(self, query: str, response: Dict[str, Any], query_embedding: Optional[List[float]] = None):
        if query_embedding is None:
            return
        vec = self._reduce(query_embedding).astype(np.float16)
        entry = json.dumps({"e": base64.b64encode(vec.tobytes()).decode("ascii"), "r": response})
        self.redis.pipeline([
            ["LPUSH", self.KEY, entry],
            ["LTRIM", self.KEY, 0, self.max_entries - 1],
            ["EXPIRE", self.KEY, self.ttl_seconds],
        ])


class NullCache:
    """Used when no cache backend is configured; every lookup is a miss."""

    def get(self, query: str, query_embedding: Optional[List[float]] = None) -> None:
        return None

    def set(self, query: str, response: Dict[str, Any], query_embedding: Optional[List[float]] = None) -> None:
        return None


def build_cache():
    """Upstash Redis when configured, SQLite on a writable disk, otherwise no cache."""
    redis = upstash_from_env()
    if redis:
        threshold = float(os.getenv("CACHE_THRESHOLD", "0.95"))
        return RedisSemanticCache(redis, threshold=threshold)
    if os.getenv("VERCEL"):
        # Vercel's filesystem is read-only outside /tmp, so SQLite can't persist there.
        print("⚠️ UPSTASH_REDIS_REST_URL/TOKEN not set; semantic cache disabled.")
        return NullCache()
    return SemanticCache()
