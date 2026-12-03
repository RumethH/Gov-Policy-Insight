# Architecture: Gov-Policy-Insight

A retrieval-augmented question-answering system over five public NSW Government policy documents. It's built as a production service rather than a notebook demo: every answer is grounded and cited, personal information is redacted from every response path, the public API is access-controlled and rate limited, and the whole system runs for about $0 a month.

**Live:** [chat-gpi.com](https://chat-gpi.com) (passcode `nsw-policy-demo`)

---

## 1. System overview

```mermaid
graph LR
    subgraph Browser
        UI["React app<br/>(Vite + TypeScript)"]
    end

    subgraph Vercel["Vercel project (Hobby plan, Sydney region)"]
        CDN["Static assets<br/>web/dist + CSP headers"]
        API["FastAPI function<br/>api/index.py → backend/main.py"]
        IDX[("Pre-built index<br/>backend/index/<br/>274 chunks × 3072-d")]
    end

    subgraph External["Managed services (free tiers)"]
        GEM["Google Gemini<br/>Flash-Lite + gemini-embedding-001"]
        GROQ["Groq<br/>(optional fallback LLM)"]
        REDIS[("Upstash Redis<br/>semantic cache + rate limits")]
    end

    UI -- "HTTPS, same origin" --> CDN
    UI -- "/api/* (HttpOnly session cookie)" --> API
    API --> IDX
    API -- "embeddings, rewrites, answers" --> GEM
    API -. "on quota / timeout" .-> GROQ
    API -- "REST" --> REDIS
```

| Layer | Technology | Why |
|---|---|---|
| Frontend | React 19, Vite, TypeScript (`web/`) | Static build served from Vercel's CDN; same origin as the API, so the session cookie works without CORS |
| API | FastAPI as one Vercel Python function | Serverless, scales to zero, free on Hobby |
| Retrieval | NumPy exact search over a committed index | 274 chunks don't need a vector database; no writable disk or extra service |
| Re-ranking | FlashRank `ms-marco-TinyBERT-L-2-v2` (ONNX) | Cross-encoder precision at ~20 ms on CPU, model shipped in the repo |
| LLM | Gemini Flash-Lite; Groq Llama 3.3 70B fallback | Highest free-tier allowance that answers within the function time limit |
| PII redaction | Microsoft Presidio + spaCy `en_core_web_md` | Strong named-entity recall within the 500 MB bundle limit |
| Cache and limits | Upstash Redis over REST | Serverless functions have no shared memory or writable disk |

---

## 2. Request lifecycle

Every question goes through `RAGChain.run()` (`backend/core/chains.py`):

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as FastAPI (/api/chat/stream)
    participant R as Upstash Redis
    participant G as Gemini
    participant F as FlashRank + Presidio

    B->>A: POST question (session cookie)
    A->>A: Verify session, prompt ≤ 1,000 chars, UUID ids
    A->>R: Rate limits (session / IP / global)
    A->>A: Prompt-injection screen
    A->>G: Embed question (8 s deadline)
    A->>R: Semantic cache lookup (cosine ≥ 0.95)
    alt cache hit
        A->>F: Redact again (defence in depth)
    else cache miss
        A->>G: Write 2 alternative phrasings (8 s deadline)
        A->>A: Parallel retrieval, top 5 per phrasing, de-duplicate
        A->>F: Re-rank 15 candidates, keep best 5
        A->>G: Grounded answer with [Source, Page] citations (30 s deadline)
        A->>F: Redact PII from the full answer
        A->>R: Cache the redacted answer
    end
    A-->>B: SSE: citations → tokens → meta → done
```

**Timings in production** (warm function): about 3.3 s end to end. Embedding takes about 0.5 s, the rewrite 0.7–0.9 s, retrieval 0.5–0.9 s, the answer 1.0–1.3 s and redaction 0.2 s or less. A cold start adds about 5 s while spaCy and the re-ranker load. Each request logs a per-stage timing line.

---

## 3. Key design decisions

### Pre-built index instead of a vector database
Ingestion (`backend/core/ingestion.py`) runs offline: PyPDFLoader, then 1,000-character chunks with 200-character overlap, then Gemini embeddings, stored in ChromaDB. `scripts/export_index.py` then exports the result to `backend/index/`:
- `embeddings.npy`: L2-normalised float32, 3.4 MB.
- `chunks.json`: text, source file name and page only. Author fields, sensitivity labels and local paths are dropped.
- `manifest.json`: SHA-256 hashes, the embedding model name and the dimensions.

At runtime, `NumpyVectorStore` searches with a single matrix-vector product. It returns the same top-5 results as ChromaDB on sampled queries. At startup the backend **refuses to load** if the files don't match the manifest, or if the query embedding model differs from the one the index was built with.

### Redact before anything leaves or is stored
Redaction runs on the **complete** answer before it's cached or sent. Streaming replays the already-redacted text word by word, so a partly streamed answer can never leak an entity that redaction would have caught. Cache hits are redacted again on the way out. In production, redaction can't be switched off, and the backend fails to start rather than fall back to a weaker PII model. An allow-list keeps public jurisdictions and policy acronyms (NSW, TAFE, OT, IoT, CISO, …) readable.

### Hard deadlines around every model call
On the free tier, a rate-limited Gemini call doesn't fail fast: the client sleeps for Google's suggested retry delay (observed at 47 s) before raising. That's longer than Vercel's 60 s function limit. So every Gemini call runs under its own wall-clock deadline: 8 s for the embedding, 8 s for the rewrite and 30 s for the answer. Rate limits, timeouts and 503s are all treated as capacity errors:
- A slow rewrite falls back to the original question.
- A failed answer falls back to Groq if `GROQ_API_KEY` is set, otherwise it returns a friendly "try again, or use your own key" message.

Visitors never see a 500 or a hung request.

### Model choice from measured limits
`gemini-flash-latest` currently resolves to a model whose free tier allows 5 requests per minute. Each question needs 2 generation calls, so the demo would serve about 2 questions a minute, and it timed out in production. Flash-Lite has a much larger free allowance and answered in 4–7 s in testing. The model, transport and thinking budget can all be overridden with environment variables.

### Fitting a 500 MB serverless bundle
The Python runtime measures about **410 MB** unzipped. Two decisions made it fit:
- Dropping the deprecated `google-generativeai` package removed 109 MB of transitive dependencies.
- Moving ChromaDB, pypdf and Streamlit into `requirements-dev.txt` keeps them out of the deployed bundle.

`CLAUDE.md` records the bundle budget as an invariant for future changes.

---

## 4. Security model

The API is publicly reachable, so every control lives in the application:

| Threat | Control | Where |
|---|---|---|
| Bots draining the LLM quota | Server-side passcode → HMAC-signed 12 h session (HttpOnly, Secure, `SameSite=Strict`, path `/api`). Only wrong passcodes count towards the 5-attempts-per-15-minutes limit, so a shared office IP can't lock people out. | `backend/core/auth.py` |
| Abuse by a logged-in visitor | 20 questions/hour per session, 60/day per IP, 300/day overall. Redis-backed, and falls back to in-memory limits if Redis is down rather than to no limit. | `backend/main.py` |
| Prompt injection | Phrase screen before any model call; the grounded prompt answers only from retrieved context | `backend/core/security.py` |
| PII in answers | Presidio on every path (plain, streamed, cached, fallback); forced on in production | `backend/core/chains.py` |
| XSS from model output | Sanitised Markdown only (`rehype-sanitize`); no raw HTML, images or `javascript:` links | `web/src/components/MessageView.tsx` |
| Framing and script injection | Strict CSP (`default-src 'self'`, no inline scripts, `frame-ancestors 'none'`), HSTS, `nosniff` | `vercel.json` |
| Leaking internals | Generic 500s with no exception text; API docs disabled in production; repository files not served | `backend/main.py`, `vercel.json` |
| Tampered or stale index | SHA-256 manifest and embedding-model check at startup | `backend/core/vectorstore.py` |
| Oversized or malformed input | 1,000-character prompts, UUID conversation ids, 16 KB request cap, key-format validation | `backend/main.py` |

**Data handling:**
- The cache stores a truncated query embedding and the **redacted** answer, never the question text.
- Conversation history and a visitor's own Gemini key stay in the browser tab (`sessionStorage`). The key is sent only as a request header to this site's API.
- Redaction applies to answers. Questions go to the model as typed, and the UI asks visitors not to enter personal information.

---

## 5. Frontend

`web/` is a dependency-light React app:
- `react-markdown`, `remark-gfm` and `rehype-sanitize` for answers.
- No state library: a `useReducer` hook (`web/src/state/useChat.ts`) manages conversations.

| Concern | Approach |
|---|---|
| Streaming | `fetch` + a small SSE parser over `/api/chat/stream` (`web/src/api/client.ts`), with a Stop button that aborts the request |
| Citations | `[file.pdf, Page N]` (including multi-page and ranges) rendered as compact chips with readable document names; a Sources list per answer |
| Sessions | `GET /api/session` on load; any 401 returns to the passcode screen with a notice |
| Layout | Collapsible sidebar (inert while closed), glass surfaces, light/dark from the OS, mobile drawer |
| Offline UI work | `VITE_USE_MOCK=true` swaps in a mock client; no backend or key needed |

The original Streamlit UI remains in `frontend/` for local use and Docker Compose.

---

## 6. Testing and verification

| Suite | Focus | Covers |
|---|---|---|
| `tests/unit` | Chain steps, vector store, cache, redaction | Rewrite parsing, citation extraction, index integrity, Redis cache behaviour |
| `tests/integration` | Component contracts | Splitter → embeddings → store, retrieval → re-rank → context |
| `tests/e2e` | Full pipeline with a stubbed LLM | Grounded answers, ambiguous-question refusal, conflicting documents |
| `tests/security` | Adversarial | Auth and rate limits, redaction on every path, prompt injection, metadata poisoning, secret leakage, error-message hygiene |
| `tests/hallucination` | Grounding | Citation presence, retrieval faithfulness, unsupported claims |
| `web/src/**/*.test.ts(x)` | Vitest + Testing Library | Passcode flow, session expiry, SSE parsing, citation chips, XSS inertness, quota banner, sidebar, own-key handling |

There are 77 backend and 24 frontend tests, all with stubbed models, so they run offline with no API key. Changes were also verified against Vercel preview deployments with real Gemini calls before merging.

---

## 7. Limitations and next steps

- **Street addresses** aren't recognised by the spaCy-based PII model; a pattern recogniser would close the gap.
- **Single-turn answers:** each question is answered independently; conversation memory is a natural next step.
- **Evaluation:** tests check structure and grounding with stubbed models. An offline evaluation set scored against the live model (answer relevance and faithfulness) would measure quality over time.
- **Cold starts** of about 5 s after idle are inherent to the free serverless tier.

---

## 8. Repository map

```text
gov-policy-insight/
├── web/                 # React frontend (Vite + TypeScript)
├── api/index.py         # Vercel entrypoint for the FastAPI app
├── backend/
│   ├── main.py          # Routes, auth and rate-limit dependencies, SSE streaming
│   ├── index/           # Pre-built document index + integrity manifest
│   └── core/
│       ├── chains.py      # RAG pipeline, deadlines, fallback, redaction order
│       ├── vectorstore.py # NumPy search over the committed index
│       ├── security.py    # Presidio redaction, injection screen
│       ├── auth.py        # Passcode, signed sessions, rate limiter
│       ├── cache.py       # Upstash semantic cache (SQLite locally)
│       ├── fallback.py    # Optional Groq fallback model
│       └── ingestion.py   # Offline PDF → ChromaDB ingestion
├── scripts/export_index.py  # ChromaDB → backend/index/
├── flashrank_models/    # Re-ranker model shipped with the deployment
├── data/                # Source policy PDFs
├── tests/               # Backend test suites
├── frontend/            # Original Streamlit UI (local use)
└── vercel.json          # Build, routing, function and security-header config
```
