import numpy as np
import pytest

from backend.core.cache import NullCache, RedisSemanticCache, build_cache


class FakeUpstash:
    """In-memory stand-in for the Upstash pipeline endpoint (list commands only)."""

    def __init__(self):
        self.lists = {}
        self.expiries = {}

    def pipeline(self, commands):
        results = []
        for cmd, key, *args in commands:
            items = self.lists.setdefault(key, [])
            if cmd == "LPUSH":
                items.insert(0, args[0])
                results.append(len(items))
            elif cmd == "LTRIM":
                start, stop = args
                self.lists[key] = items[start: stop + 1]
                results.append("OK")
            elif cmd == "LRANGE":
                start, stop = args
                results.append(items[start: stop + 1])
            elif cmd == "EXPIRE":
                self.expiries[key] = args[0]
                results.append(1)
            else:  # pragma: no cover
                raise AssertionError(cmd)
        return results


def _vec(seed: int, dims: int = 3072) -> list:
    return np.random.default_rng(seed).normal(size=dims).tolist()


@pytest.mark.unit
def test_same_embedding_hits_and_different_misses() -> None:
    cache = RedisSemanticCache(FakeUpstash())
    response = {"answer": "[NAME] leads the policy.", "citations": [{"source": "a.pdf", "page": 1}]}
    cache.set("q", response, query_embedding=_vec(1))

    assert cache.get("q", query_embedding=_vec(1)) == response
    assert cache.get("other", query_embedding=_vec(2)) is None


@pytest.mark.unit
def test_near_duplicate_embedding_hits() -> None:
    cache = RedisSemanticCache(FakeUpstash())
    base = np.array(_vec(3))
    cache.set("q", {"answer": "a", "citations": []}, query_embedding=base.tolist())
    nudged = base + np.random.default_rng(4).normal(scale=0.02, size=base.shape)

    assert cache.get("q2", query_embedding=nudged.tolist()) is not None


@pytest.mark.unit
def test_entries_are_capped_and_expire() -> None:
    redis = FakeUpstash()
    cache = RedisSemanticCache(redis, max_entries=3)
    for i in range(5):
        cache.set(f"q{i}", {"answer": str(i), "citations": []}, query_embedding=_vec(10 + i))

    assert len(redis.lists[RedisSemanticCache.KEY]) == 3
    assert redis.expiries[RedisSemanticCache.KEY] == cache.ttl_seconds
    assert cache.get("q0", query_embedding=_vec(10)) is None  # evicted
    assert cache.get("q4", query_embedding=_vec(14))["answer"] == "4"


@pytest.mark.security
def test_cache_never_stores_raw_query_text() -> None:
    redis = FakeUpstash()
    cache = RedisSemanticCache(redis)
    cache.set("my private question about Jane Citizen", {"answer": "x", "citations": []}, query_embedding=_vec(5))

    assert "Jane Citizen" not in redis.lists[RedisSemanticCache.KEY][0]


@pytest.mark.unit
def test_missing_embedding_is_a_miss() -> None:
    cache = RedisSemanticCache(FakeUpstash())
    cache.set("q", {"answer": "x", "citations": []}, query_embedding=None)
    assert cache.get("q", query_embedding=None) is None


@pytest.mark.unit
def test_build_cache_without_upstash_on_vercel_is_disabled(monkeypatch) -> None:
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_TOKEN", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    assert isinstance(build_cache(), NullCache)


@pytest.mark.unit
def test_sqlite_cache_creates_missing_folder(tmp_path, monkeypatch) -> None:
    """A fresh clone has no chroma_db/ folder; the local cache must still start."""
    from backend.core.cache import SemanticCache

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key-not-used")
    db_path = tmp_path / "chroma_db" / "cache.sqlite"
    cache = SemanticCache(db_path=str(db_path))

    cache.set("q", {"answer": "a", "citations": []}, query_embedding=[1.0, 0.0])
    assert db_path.exists()
    assert cache.get("q", query_embedding=[1.0, 0.0]) == {"answer": "a", "citations": []}
