# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

**Run the backend (FastAPI):**
```bash
uvicorn backend.main:app --reload --port 8000
```

**Run the frontend (React, proxies `/api` to :8000):**
```bash
npm --prefix web install
npm --prefix web run dev
```
`VITE_USE_MOCK=true` runs it without a backend; `VITE_API_PROXY=https://chat-gpi.com` points it at the live API. The legacy Streamlit UI still runs with `CHATGPI_API_BASE_URL=http://localhost:8000 streamlit run frontend/app.py`.

**Frontend tests and build:**
```bash
npm --prefix web test
npm --prefix web run build
```

**Run with Docker Compose (backend + legacy Streamlit UI):**
```bash
docker-compose up --build
```

**Install everything for local work (backend, Streamlit, ingestion, tests):**
```bash
pip install -r requirements-dev.txt
```
`requirements.txt` is the backend runtime only — it is what Vercel bundles (500 MB limit), so keep it slim.

**Update the preloaded documents (only when PDFs in `data/` change):**
```bash
python backend/core/ingestion.py
python scripts/export_index.py
```
Ingestion builds `chroma_db/` locally; the export writes the committed, read-only index in `backend/index/` that the backend actually serves from.

**Run all tests:**
```bash
pytest tests/
```

**Run a specific test category:**
```bash
pytest tests/unit/
pytest tests/integration/
pytest tests/e2e/
pytest tests/security/
pytest tests/hallucination/
pytest -m unit          # by marker
pytest -m "not e2e"    # exclude expensive tests
```

**Run a single test file:**
```bash
pytest tests/unit/test_security_pii_redaction.py -v
```

## Environment Variables

Copy `.env.example` to `.env`. Required keys:
- `GOOGLE_API_KEY` — Gemini LLM and embeddings
- `DEMO_PASSCODE`, `SESSION_SECRET` — server-side passcode gate and session signing (both required in production)
- `UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN` — semantic cache + rate limits on Vercel
- `GROQ_API_KEY` — optional free fallback LLM when the Gemini quota is exhausted
- `REWRITE_COUNT` (default 2), `RATE_LIMIT_SESSION_PER_HOUR` / `RATE_LIMIT_IP_PER_DAY` / `RATE_LIMIT_GLOBAL_PER_DAY`, `CACHE_THRESHOLD`
- `CHROMA_DB_PATH` — ingestion only, defaults to `./chroma_db`
- `CACHE_DB_PATH` — SQLite cache for local/Docker runs when Upstash isn't configured
- `PII_REDACTION_ENABLED` — `true`/`false`, defaults to `true`; ignored (forced on) in production
- `LANGCHAIN_API_KEY` + `LANGCHAIN_TRACING_V2=true` — optional LangSmith observability
- `CHATGPI_API_BASE_URL` — used by the frontend when `mode == "api"`, defaults to `http://localhost:8000`

## Architecture

The app is a RAG system for querying NSW Government policy PDFs. One Vercel project serves both parts: a **React frontend** (`web/`, built to `web/dist`) and a **FastAPI backend** (`api/index.py`). All backend routes live under `/api`; see `VERCEL_DEPLOYMENT.md` and `RAG_ARCHITECTURE.md`. The original Streamlit UI in `frontend/` is kept for local use and Docker Compose.

### RAG Pipeline (`backend/core/chains.py` — `RAGChain`)

Every query through `RAGChain.run()` follows this sequence:

1. **Injection check** (`SecurityManager.check_injection`) — blacklist of prompt injection phrases; blocked queries return early.
2. **Embedding** — pre-computes a single query embedding (reused across steps to save API calls).
3. **Semantic cache lookup** (`build_cache()` → Upstash Redis on Vercel, SQLite locally) — cosine similarity ≥ 0.95; a hit skips steps 4–7.
4. **Multi-query rewrite** (`rewrite_query`) — generates `REWRITE_COUNT` (default 2) query variants via the LLM.
5. **Parallel retrieval** — `ThreadPoolExecutor` fetches k=5 docs per query variant from `NumpyVectorStore` (`backend/core/vectorstore.py`, exact dot-product search over the committed index); original query reuses the pre-computed embedding.
6. **Re-ranking** (`rerank_docs`) — FlashRank cross-encoder re-ranks the top 15 unique docs; top 5 pass to generation.
7. **LLM generation** (`generate_response`) — Gemini Flash-Lite (`GEMINI_MODEL`; the full Flash free tier is ~5 requests/minute) with a grounded system prompt that enforces `[Source, Page X]` citations. Every Gemini call has a hard deadline (`EMBED_`/`REWRITE_`/`GENERATE_DEADLINE_SECONDS`) because the client sleeps through 429 retry delays. On a quota, timeout or 503 error it retries once with the Groq fallback (`backend/core/fallback.py`) if configured, else returns the BYO-key message.
8. **PII redaction** (`SecurityManager.redact_pii`) — Presidio replaces names, emails, phones, locations, etc., in the final answer.
9. **Cache write** — the redacted result is cached if non-empty.

Streaming never bypasses redaction: with `stream=True` the full answer is generated and redacted first, then replayed word by word. Cache hits are redacted again before returning.

### Frontend (`web/`)

React 19 + Vite + TypeScript. `web/src/api/client.ts` is the HTTP client: login, `GET /api/session`, and an SSE reader for `/api/chat/stream`. `web/src/state/useChat.ts` is a `useReducer` store whose conversations live in `sessionStorage` only. `web/src/state/documents.ts` turns `[file.pdf, Page N]` citations into chips. Model output is rendered with `react-markdown` + `rehype-sanitize` only; never use `dangerouslySetInnerHTML`. `vercel.json` sets a strict CSP (no inline scripts), so don't add inline `<script>` tags or third-party origins without updating it.

### Legacy frontend (`frontend/`)

`frontend/app.py` is the original Streamlit UI. `FastAPIChatService` logs in through `/api/auth` and sends the Bearer token; `LocalRAGChatService` imports `RAGChain` in-process. It's used by Docker Compose and for local experiments, not by the live site.

### Ingestion (`backend/core/ingestion.py`)

Run once (or when new PDFs are added to `data/`). Loads all PDFs via `PyPDFLoader`, splits into 1000-char chunks with 200-char overlap, and batches embeddings 50 at a time with 65-second delays (Google AI Free Tier rate limit: 100 RPM). Output persists to `chroma_db/`.

### Security (`backend/core/security.py`, `backend/core/auth.py`, `backend/main.py`)

`SecurityManager` wraps Microsoft Presidio with `en_core_web_md` (mid-size spaCy model). `check_injection()` is a fast blacklist check. `redact_pii()` replaces entities with typed labels (`[NAME]`, `[EMAIL]`, etc.). In production a failure to load `en_core_web_md` is fatal rather than falling back to the default engine.

The backend is publicly reachable, so `main.py` enforces: server-side passcode (`POST /api/auth`) → HMAC-signed 12 h session (HttpOnly cookie or Bearer token); per-session/per-IP/global question limits and passcode-attempt limits (Upstash, in-memory fallback); prompt ≤1000 chars, UUID conversation ids, 16 KB body cap; generic 500s that never echo exception text; `/api/docs` disabled in production.

### Semantic Cache (`backend/core/cache.py`)

`build_cache()` picks `RedisSemanticCache` (Upstash REST; stores a truncated 768-dim float16 embedding + the redacted answer, never the raw query; capped at 300 entries) when Upstash is configured, `NullCache` on Vercel without it, else the SQLite `SemanticCache` for local/Docker. Threshold 0.95 — intentionally high to avoid false cache hits on policy queries with subtle differences.

### Test Structure

Tests are organized by concern, not by layer:
- `tests/unit/` — isolated chain method tests using `conftest.py`'s `fake_chain` fixture (no real LLM/DB calls).
- `tests/integration/` — component interaction tests (splitter→embeddings, retrieval→rerank→context).
- `tests/e2e/` — full pipeline tests with stubbed LLM; test policy query grounding, ambiguous query refusal, and conflicting doc behavior.
- `tests/security/` — prompt injection, metadata poisoning, malicious ingestion inputs, env secret leakage.
- `tests/hallucination/` — citation presence, retrieval faithfulness, unsupported claims.

The `fake_chain` fixture in `conftest.py` builds a `RAGChain` via `object.__new__()` and monkey-patches all external dependencies (`llm`, `vectorstore`, `embeddings`, `cache`, `ranker`, `security`) with in-memory fakes.

## Key Invariants

- `backend/index/` must be re-exported whenever `chroma_db/` changes, and queries must use the same embedding model the index was built with (`gemini-embedding-001`); the manifest hash and model checks enforce this at startup.
- The Vercel bundle is ~410 MB of a 500 MB limit. Don't add runtime dependencies to `requirements.txt` without checking size (`google-generativeai` alone pulls in 109 MB).
- In Docker, `CACHE_DB_PATH` must resolve to a path **inside the `chroma_db` volume**; otherwise the SQLite file is lost on restart.
- FlashRank's model is committed in `flashrank_models/ms-marco-TinyBERT-L-2-v2/`; the serverless runtime can't download it.
- The frontend imports `backend.core.chains` directly in `LocalRAGChatService` — both services must run in the same Python environment for this mode to work.
