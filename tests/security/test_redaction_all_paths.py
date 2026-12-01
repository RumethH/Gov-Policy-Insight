"""PII redaction must apply to every answer path: plain, streamed, cached and fallback."""
from typing import Any, Dict, List

import pytest
from google.api_core.exceptions import ResourceExhausted
from langchain_core.documents import Document

from backend.core.chains import RAGChain, _is_quota_error

RAW_ANSWER = "Contact John Doe for the cyber policy [policy.pdf, Page 2]."
REDACTED = "Contact [NAME] for the cyber policy [policy.pdf, Page 2]."


class RecordingCache:
    def __init__(self, hit: Dict[str, Any] = None):
        self.hit = hit
        self.stored: List[Dict[str, Any]] = []

    def get(self, query, **kwargs):
        return self.hit

    def set(self, query, response, **kwargs):
        self.stored.append(dict(response))


def _chain(cache: RecordingCache, generate=None, fallback_llm=None) -> RAGChain:
    chain = object.__new__(RAGChain)
    doc = Document(page_content="Cyber policy text", metadata={"source": "policy.pdf", "page": 2})
    chain.security = type("S", (), {
        "check_injection": lambda self, text: False,
        "redact_pii": lambda self, text: text.replace("John Doe", "[NAME]"),
    })()
    chain.rewrite_query = lambda q: [q]
    chain.retrieve_docs = lambda q, k=5, **kwargs: [doc]
    chain.rerank_docs = lambda query, docs: docs
    chain.generate_response = generate or (
        lambda query, docs, **kwargs: {"answer": RAW_ANSWER, "citations": [{"source": "policy.pdf", "page": 2}]}
    )
    chain.embeddings = type("E", (), {"embed_query": lambda self, q: [0.1] * 8})()
    chain.cache = cache
    chain.fallback_llm = fallback_llm
    return chain


def _collect(stream_result) -> str:
    gen, _citations = stream_result
    return "".join(chunk.content for chunk in gen)


@pytest.mark.security
def test_streamed_answer_is_redacted_and_cached_redacted(monkeypatch) -> None:
    monkeypatch.setenv("PII_REDACTION_ENABLED", "true")
    cache = RecordingCache()

    streamed = _collect(_chain(cache).run("Who do I contact?", stream=True))

    assert streamed == REDACTED
    assert cache.stored and cache.stored[0]["answer"] == REDACTED


@pytest.mark.security
def test_non_stream_answer_is_cached_redacted(monkeypatch) -> None:
    monkeypatch.setenv("PII_REDACTION_ENABLED", "true")
    cache = RecordingCache()

    result = _chain(cache).run("Who do I contact?")

    assert result["answer"] == REDACTED
    assert cache.stored[0]["answer"] == REDACTED


@pytest.mark.security
@pytest.mark.parametrize("stream", [False, True])
def test_cache_hit_is_redacted_again(monkeypatch, stream) -> None:
    """An entry written before the fix (unredacted) must not leak on a cache hit."""
    monkeypatch.setenv("PII_REDACTION_ENABLED", "true")
    cache = RecordingCache(hit={"answer": RAW_ANSWER, "citations": []})

    result = _chain(cache).run("Who do I contact?", stream=stream)
    answer = _collect(result) if stream else result["answer"]

    assert answer == REDACTED


@pytest.mark.security
def test_production_forces_redaction_on(monkeypatch) -> None:
    monkeypatch.setenv("PII_REDACTION_ENABLED", "false")
    monkeypatch.setenv("VERCEL_ENV", "production")

    result = _chain(RecordingCache()).run("Who do I contact?")

    assert result["answer"] == REDACTED


@pytest.mark.security
def test_redaction_can_be_disabled_outside_production(monkeypatch) -> None:
    monkeypatch.setenv("PII_REDACTION_ENABLED", "false")
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)

    result = _chain(RecordingCache()).run("Who do I contact?")

    assert result["answer"] == RAW_ANSWER


@pytest.mark.security
def test_fallback_llm_answer_is_redacted(monkeypatch) -> None:
    monkeypatch.setenv("PII_REDACTION_ENABLED", "true")
    fallback = object()

    def generate(query, docs, llm=None, **kwargs):
        if llm is not fallback:
            raise ResourceExhausted("quota")
        return {"answer": RAW_ANSWER, "citations": []}

    result = _chain(RecordingCache(), generate=generate, fallback_llm=fallback).run("Who do I contact?")

    assert result["answer"] == REDACTED
    assert result["metadata"] == {"fallback_model": True}


@pytest.mark.unit
def test_quota_without_fallback_returns_budget_message() -> None:
    def generate(query, docs, **kwargs):
        raise ResourceExhausted("quota")

    result = _chain(RecordingCache(), generate=generate).run("Who do I contact?")

    assert result["metadata"]["quota_exceeded"] is True
    assert result["metadata"]["user_key_used"] is False


@pytest.mark.unit
def test_wrapped_quota_error_is_detected() -> None:
    try:
        try:
            raise ResourceExhausted("quota")
        except ResourceExhausted as inner:
            raise RuntimeError("Error embedding content") from inner
    except RuntimeError as outer:
        assert _is_quota_error(outer)

    assert not _is_quota_error(ValueError("other"))


@pytest.mark.unit
def test_rest_429_is_detected_as_quota() -> None:
    from google.api_core.exceptions import TooManyRequests

    assert _is_quota_error(TooManyRequests("429 free tier per-minute limit"))


@pytest.mark.unit
def test_slow_generation_is_cut_off_and_returns_quota_message(monkeypatch) -> None:
    """A rate-limited client sleeps before raising; the deadline must stop the request waiting."""
    import time

    monkeypatch.setenv("GENERATE_DEADLINE_SECONDS", "0.2")

    def slow_generate(query, docs, **kwargs):
        time.sleep(2)
        return {"answer": "too late", "citations": []}

    started = time.perf_counter()
    result = _chain(RecordingCache(), generate=slow_generate).run("Who do I contact?")

    assert time.perf_counter() - started < 1.5
    assert result["metadata"]["quota_exceeded"] is True


@pytest.mark.unit
def test_slow_rewrite_falls_back_to_original_query(monkeypatch) -> None:
    import time

    monkeypatch.setenv("REWRITE_DEADLINE_SECONDS", "0.2")
    monkeypatch.setenv("PII_REDACTION_ENABLED", "true")
    chain = _chain(RecordingCache())

    def slow_rewrite(q):
        time.sleep(2)
        return [q, "variant"]

    chain.rewrite_query = slow_rewrite
    result = chain.run("Who do I contact?")

    assert result["answer"] == REDACTED


@pytest.mark.unit
def test_gemini_timeout_returns_message_not_500() -> None:
    from google.api_core.exceptions import DeadlineExceeded

    def generate(query, docs, **kwargs):
        raise DeadlineExceeded("504 Deadline Exceeded")

    result = _chain(RecordingCache(), generate=generate).run("Who do I contact?")

    assert result["metadata"]["quota_exceeded"] is True
