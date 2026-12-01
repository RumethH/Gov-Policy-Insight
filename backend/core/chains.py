import os
import sys
from pathlib import Path
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv

# Add project root to sys.path to allow absolute imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# Import necessary LangChain and other components
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.documents import Document
from flashrank import Ranker, RerankRequest

from backend.core.security import SecurityManager
from backend.core.cache import build_cache
from backend.core.vectorstore import EMBEDDING_MODEL, NumpyVectorStore
from backend.core.fallback import build_fallback_llm
from backend.core.settings import is_production

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FLASHRANK_DIR = PROJECT_ROOT / "flashrank_models"
# Flash-Lite: the full Flash model's free tier allows only ~5 requests/minute (each question
# uses 2), and it regularly ran past serverless time limits. Override with GEMINI_MODEL.
LLM_MODEL = "gemini-flash-lite-latest"

try:
    # ResourceExhausted (gRPC) subclasses TooManyRequests (REST); both are HTTP 429.
    # Timeouts and 503s are treated the same way: the model is busy, so fall back or
    # tell the visitor to retry rather than returning a 500.
    from google.api_core.exceptions import DeadlineExceeded, ServiceUnavailable, TooManyRequests
    _CAPACITY_ERRORS: tuple = (TooManyRequests, DeadlineExceeded, ServiceUnavailable)
except ImportError:  # pragma: no cover
    _CAPACITY_ERRORS = ()

import concurrent.futures as _futures

# Gemini calls run here so each can be given a hard wall-clock limit. On a 429 the
# client sleeps for Google's suggested retry delay (often 30-60 s) before raising,
# which would blow a serverless function's time limit; the deadline cuts that short.
_LLM_EXECUTOR = _futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="gemini")


class LLMDeadlineExceeded(RuntimeError):
    """A Gemini call didn't finish within its time budget (usually a rate limit)."""


def _deadline(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _call_with_deadline(fn, seconds: float):
    future = _LLM_EXECUTOR.submit(fn)
    try:
        return future.result(timeout=seconds)
    except _futures.TimeoutError:
        future.cancel()
        raise LLMDeadlineExceeded(f"call exceeded {seconds:.0f}s")


def redaction_enabled() -> bool:
    """PII redaction can only be switched off outside production."""
    if is_production():
        return True
    return os.getenv("PII_REDACTION_ENABLED", "true").lower() == "true"


def rewrite_count() -> int:
    """How many query variants to generate (0 disables the rewrite LLM call)."""
    try:
        return max(0, min(5, int(os.getenv("REWRITE_COUNT", "2"))))
    except ValueError:
        return 2


def _is_quota_error(exc: BaseException) -> bool:
    """True if exc, or anything it wraps, is a Gemini quota, rate-limit or capacity error.

    The embeddings client re-raises ResourceExhausted wrapped in GoogleGenerativeAIError,
    so the cause chain has to be walked rather than checking the outer type only.
    """
    seen = set()
    current: Optional[BaseException] = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, LLMDeadlineExceeded):
            return True
        if _CAPACITY_ERRORS and isinstance(current, _CAPACITY_ERRORS):
            return True
        current = current.__cause__ or current.__context__
    return False


def _gemini_llm(api_key: Optional[str] = None) -> ChatGoogleGenerativeAI:
    kwargs: Dict[str, Any] = {"google_api_key": api_key} if api_key else {}
    # Optional tuning, mainly for serverless hosts with a hard request time limit:
    #   GEMINI_MODEL           model name (default: gemini-flash-lite-latest)
    #   GEMINI_TRANSPORT       "rest" or "grpc" (client default: grpc)
    #   GEMINI_THINKING_BUDGET thinking tokens; 0 disables thinking on models that allow it
    transport = os.getenv("GEMINI_TRANSPORT")
    if transport:
        kwargs["transport"] = transport
    thinking_budget = os.getenv("GEMINI_THINKING_BUDGET")
    if thinking_budget not in (None, ""):
        kwargs["thinking_budget"] = int(thinking_budget)
    return ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_MODEL", LLM_MODEL),
        temperature=0,
        convert_system_message_to_human=True,
        # The client retries quota errors with exponential backoff (6 tries by default),
        # which can outlast a serverless request. Fail fast and use the fallback instead.
        max_retries=1,
        timeout=float(os.getenv("GEMINI_TIMEOUT_SECONDS", "25")),
        **kwargs,
    )


class _Chunk:
    def __init__(self, content: str):
        self.content = content


def _word_stream(text: str):
    words = text.split(" ")
    for i, word in enumerate(words):
        yield _Chunk(word + (" " if i < len(words) - 1 else ""))


class RAGChain:
    def __init__(self):
        """
        Initialize the RAG components:
        1. Embeddings + read-only vector index (exported from ChromaDB)
        2. LLM (Gemini), plus an optional free fallback LLM
        3. Re-ranker (FlashRank)
        4. Security Manager
        5. Semantic Cache
        """
        self.embeddings = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)
        self.vectorstore = NumpyVectorStore(embedding_function=self.embeddings)

        self.llm = _gemini_llm()
        self.fallback_llm = build_fallback_llm()

        # The model ships with the deployment; never download at runtime.
        self.ranker = Ranker(cache_dir=str(FLASHRANK_DIR))

        self.security = SecurityManager()
        self.cache = build_cache()

    def rewrite_query(self, query: str, llm=None) -> List[str]:
        """
        Multi-Query approach: Generate multiple versions of the user query to improve retrieval.
        """
        count = rewrite_count()
        if count == 0:
            return [query]

        _llm = llm or self.llm
        prompt = ChatPromptTemplate.from_template("""
        You are an AI language model assistant. Your task is to generate {count}
        different versions of the given user question to retrieve relevant documents from a vector
        database. By generating multiple perspectives on the user question, your goal is to help
        the user overcome some of the limitations of the distance-based similarity search.

        Provide these alternative questions separated by newlines.
        Original question: {question}
        """)

        chain = prompt | _llm
        response = chain.invoke({"question": query, "count": count})

        # Split by newline, clean up, and cap at the configured count
        queries = [q.strip() for q in response.content.split("\n") if q.strip()][:count]
        # Include original query
        if query not in queries:
            queries.append(query)

        return queries

    def retrieve_docs(self, query: str, k: int = 10, query_embedding: Optional[List[float]] = None) -> List[Any]:
        """
        Retrieve relevant documents from the vector store.
        """
        if query_embedding:
            return self.vectorstore.similarity_search_by_vector(query_embedding, k=k)
        return self.vectorstore.similarity_search(query, k=k)

    def rerank_docs(self, query: str, docs: List[Any]) -> List[Any]:
        """
        Use FlashRank to re-rank the retrieved documents for better precision.
        """
        if not docs:
            return []

        # Format docs for FlashRank
        passages = []
        for i, doc in enumerate(docs):
            passages.append({
                "id": i,
                "text": doc.page_content,
                "meta": doc.metadata
            })

        rerank_request = RerankRequest(
            query=query,
            passages=passages
        )

        results = self.ranker.rerank(rerank_request)

        # Reconstruct LangChain Document objects from ranked results
        ranked_docs = []
        for res in results:
            ranked_docs.append(Document(
                page_content=res["text"],
                metadata=res["meta"]
            ))

        return ranked_docs

    def generate_response(self, query: str, context_docs: List[Any], stream: bool = False, llm=None) -> Any:
        """
        Generate a final response using the retrieved context and a RAG prompt.
        Ensures citations are included.
        """
        context_text = "\n\n".join([
            f"--- Context {i+1} ---\nSource: {doc.metadata.get('source', 'Unknown')}\nPage: {doc.metadata.get('page', 'Unknown')}\nContent: {doc.page_content}"
            for i, doc in enumerate(context_docs)
        ])

        prompt = ChatPromptTemplate.from_template("""
        You are a helpful policy assistant specializing in NSW Government policies.
        Your goal is to provide accurate information based ONLY on the provided context.

        Instructions:
        1. Use the provided context to answer the question.
        2. If the answer is not in the context, say "I don't know" or "The provided documents do not contain this information." Do not hallucinate.
        3. ALWAYS include citations in your answer using the format [Source, Page X].
        4. Be professional and concise.

        Context:
        {context}

        Question:
        {query}

        Answer:
        """)

        _llm = llm or self.llm
        chain = prompt | _llm

        # Extract unique citations
        citations = []
        seen = set()
        for doc in context_docs:
            source = os.path.basename(doc.metadata.get('source', 'Unknown'))
            page = doc.metadata.get('page', 'Unknown')
            cite_str = f"{source} (Page {page})"
            if cite_str not in seen:
                citations.append({
                    "source": source,
                    "page": page
                })
                seen.add(cite_str)

        if stream:
            return chain.stream({"context": context_text, "query": query}), citations
        else:
            response = chain.invoke({"context": context_text, "query": query})
            return {
                "answer": response.content,
                "citations": citations
            }

    def _redact(self, text: str) -> str:
        if redaction_enabled() and text:
            return self.security.redact_pii(text)
        return text

    def run(self, query: str, stream: bool = False, api_key: Optional[str] = None) -> Any:
        """
        The main entry point for the RAG pipeline.

        Every answer is generated in full and PII-redacted before it is cached or returned,
        including when the caller asks for a stream: the stream replays the already-redacted
        text. If api_key is provided, request-scoped LLM/embedding instances are used.
        """
        import concurrent.futures
        import time

        timings: List[str] = []
        started = last = time.perf_counter()

        def _mark(stage: str) -> None:
            nonlocal last
            now = time.perf_counter()
            timings.append(f"{stage}={now - last:.2f}s")
            last = now

        def _respond(result: Dict[str, Any]):
            if timings:
                print(f"⏱ pipeline total={time.perf_counter() - started:.2f}s " + " ".join(timings))
            if stream:
                return _word_stream(result["answer"]), result.get("citations", [])
            return result

        def _quota_response(user_key_used: bool):
            if user_key_used:
                msg = "Your API key's quota is also exhausted. Please try again later or use a different key."
            else:
                msg = (
                    "The demo has reached its free AI usage limit for the moment. "
                    "Please try again in a minute, or paste your own Google Gemini API key "
                    "in the sidebar to keep exploring."
                )
            return _respond({"answer": msg, "citations": [], "metadata": {"quota_exceeded": True, "user_key_used": user_key_used}})

        # 0. Security Check (before any LLM or embedding calls)
        if self.security.check_injection(query):
            return _respond({
                "answer": "Potential prompt injection detected. Request denied.",
                "citations": []
            })

        # Request-scoped LLM/embeddings when the caller supplies their own API key.
        # When api_key is None, _llm stays None and methods fall back to self.llm internally.
        _llm = None
        _embeddings = self.embeddings
        if api_key:
            _llm = _gemini_llm(api_key)
            _embeddings = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL, google_api_key=api_key)

        # The free fallback LLM only covers the demo's own key, never a visitor's key.
        fallback_llm = None if api_key else getattr(self, "fallback_llm", None)

        # Pre-compute query embedding once to save API calls
        query_embedding = None
        try:
            query_embedding = _call_with_deadline(
                lambda: _embeddings.embed_query(query), _deadline("EMBED_DEADLINE_SECONDS", 8)
            )
        except Exception as e:
            if _is_quota_error(e):
                return _quota_response(bool(api_key))
            print(f"⚠️ Embedding generation failed: {type(e).__name__}")
        _mark("embed")

        # 1. Semantic Cache Check (cached answers are redacted again as defence in depth)
        try:
            cached_response = self.cache.get(query, query_embedding=query_embedding)
            _mark("cache_get")
            if cached_response:
                cached_response = dict(cached_response)
                cached_response["answer"] = self._redact(cached_response.get("answer", ""))
                return _respond(cached_response)
        except Exception as e:
            print(f"⚠️ Cache check failed: {type(e).__name__}")

        # 2. Multi-Query Rewrite
        try:
            queries = _call_with_deadline(
                (lambda: self.rewrite_query(query, llm=_llm)) if _llm else (lambda: self.rewrite_query(query)),
                _deadline("REWRITE_DEADLINE_SECONDS", 8),
            )
        except Exception as e:
            # A definite 429 means generation would be refused too, so answer at once.
            # A slow rewrite (deadline) just loses the extra phrasings.
            if (
                _is_quota_error(e)
                and not isinstance(e, LLMDeadlineExceeded)
                and not isinstance(e, DeadlineExceeded)
                and not fallback_llm
            ):
                return _quota_response(bool(api_key))
            print(f"⚠️ Query rewrite failed: {type(e).__name__}. Falling back to original query.")
            queries = [query]
        _mark("rewrite")

        # 3. Parallel Retrieval
        all_docs = []
        with concurrent.futures.ThreadPoolExecutor() as executor:
            futures = []
            for q in queries:
                if q == query and query_embedding:
                    futures.append(executor.submit(self.retrieve_docs, q, k=5, query_embedding=query_embedding))
                else:
                    futures.append(executor.submit(self.retrieve_docs, q, k=5))

            for future in concurrent.futures.as_completed(futures):
                try:
                    all_docs.extend(future.result())
                except Exception as exc:
                    print(f"Query retrieval generated an exception: {type(exc).__name__}")

        # Deduplicate docs based on content
        unique_docs = []
        seen_content = set()
        for doc in all_docs:
            if doc.page_content not in seen_content:
                unique_docs.append(doc)
                seen_content.add(doc.page_content)

        # 4. Throttled Re-ranking (Limit input to top 15 docs for speed)
        docs_to_rerank = unique_docs[:15]
        _mark("retrieve")
        ranked_docs = self.rerank_docs(query, docs_to_rerank)
        _mark("rerank")

        # 5. Generate the full answer (top 5 re-ranked docs), falling back on quota errors
        gen_kwargs = {"llm": _llm} if _llm else {}
        try:
            response = _call_with_deadline(
                lambda: self.generate_response(query, ranked_docs[:5], stream=False, **gen_kwargs),
                _deadline("GENERATE_DEADLINE_SECONDS", 30),
            )
        except Exception as e:
            if not _is_quota_error(e):
                raise
            if not fallback_llm:
                return _quota_response(bool(api_key))
            try:
                response = _call_with_deadline(
                    lambda: self.generate_response(query, ranked_docs[:5], stream=False, llm=fallback_llm),
                    _deadline("GENERATE_DEADLINE_SECONDS", 30),
                )
                response["metadata"] = {"fallback_model": True}
            except Exception as fallback_exc:
                print(f"⚠️ Fallback LLM failed: {type(fallback_exc).__name__}")
                return _quota_response(False)
        _mark("generate")

        # 6. Redact PII before the answer is cached or leaves the backend
        response["answer"] = self._redact(response.get("answer", ""))
        _mark("redact")

        # 7. Cache only non-empty, already-redacted answers
        if response.get("answer", "").strip():
            try:
                self.cache.set(query, response, query_embedding=query_embedding)
            except Exception as e:
                print(f"⚠️ Cache write failed: {type(e).__name__}")
        else:
            print("⚠️ Warning: Empty response generated. Not caching.")
        _mark("cache_set")

        return _respond(response)


if __name__ == "__main__":
    # Quick testing logic
    chain = RAGChain()
    query = "What is the NSW Cyber Security Policy?"
    print(f"\n--- Testing Query: {query} ---\n")

    response = chain.run(query)

    print("ANSWER:")
    print(response["answer"])
    print("\nCITATIONS:")
    for cite in response["citations"]:
        print(f"- {cite['source']} (Page {cite['page']})")
