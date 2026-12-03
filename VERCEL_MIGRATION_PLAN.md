# Migration: AWS EC2 → Vercel (completed December 2026)

**Goal:** run chatGPI for about $0/month on Vercel's Hobby plan, with the 5 NSW policy PDFs preloaded, and with every existing safeguard kept or strengthened: the injection check, Presidio PII redaction, the passcode gate, bring-your-own key and the quota fallback.

**Starting point:**
- A 1 GB EC2 instance (about $16/month) running Docker Compose behind Nginx.
- A Streamlit UI and a FastAPI backend.
- ChromaDB built on the server.

## Outcome

| | Before (EC2) | After (Vercel) |
|---|---|---|
| Monthly cost | ~$16 | ~$0 (free tiers) |
| Frontend | Streamlit behind Nginx | React + Vite, static on Vercel's CDN, strict CSP |
| Backend | FastAPI container | FastAPI as one serverless function (~410 MB of a 500 MB bundle) |
| Vector search | ChromaDB on a server volume | Pre-built NumPy index committed with an integrity manifest |
| Access control | Streamlit-side passcode + private Docker network | Server-side passcode, signed HttpOnly sessions, Redis-backed rate limits |
| Redaction | Non-streamed answers only | Every path (plain, streamed, cached, fallback), forced on in production |
| HTTPS | Certbot on the host | Vercel-managed certificates for chat-gpi.com |

## What changed from the plan below

The plan was carried out in two parts (backend, then frontend), followed by a domain cutover. Deploying real traffic surfaced issues that local tests with stubbed models couldn't:
- **Free-tier rate limit:** `gemini-flash-latest` resolves to a model whose free tier allows 5 requests per minute, and the Gemini client sleeps through 429 retry delays (about 47 s). Production timed out at Vercel's 60 s limit. The fix: default to **Flash-Lite**, and put **hard deadlines** on every model call, treating 429s, timeouts and 503s as capacity errors.
- **Login lockout:** the passcode rate limit counted successful logins, which could lock out several visitors on one network. Now only wrong passcodes count.
- **Over-redaction:** Presidio redacted public names ("NSW", "TAFE") as locations and "OT" as a person. An allow-list fixed it.
- **Exposed files:** Vercel's default static output exposed repository files. The site now serves only the built frontend.
- **Missing cache folder:** a fresh clone crashed because the local SQLite cache folder didn't exist. The cache now creates it.

The original plan follows, kept as written for reference.

---

## Part A — Backend on Vercel (security intact)

### A0. Feasibility (measured)

Downloaded the slim runtime dependency set as Linux / CPython 3.12 wheels (what Vercel builds with):
fastapi, langchain-core, langchain-google-genai, **presidio-analyzer, presidio-anonymizer, spaCy +
en_core_web_md**, flashrank (+ onnxruntime), numpy, upstash-redis, itsdangerous, groq.

- **Total unzipped: ~386 MB** against Vercel's **500 MB** Python bundle limit → fits, with ~100 MB headroom.
- Biggest items: onnxruntime 72 MB, numpy 61 MB, en_core_web_md 53 MB, blis 29 MB, phonenumbers 21 MB.
- Dropped from the runtime: chromadb, langchain-community, pypdf, streamlit, pyarrow,
  google-api-python-client, pytest. These were most of the 2.3 GB local venv.
- Memory: Hobby functions get 2 GB; spaCy md + Presidio + FlashRank load in roughly 500–700 MB.
- Cold start: expect ~5–10 s on the first request after idle (spaCy model load). Acceptable for a demo;
  the UI shows a "warming up" state.

Branch: `feat/vercel-backend`, cut from `feat/api-key-strategy` (it holds the passcode/BYO-key work
and is 4 commits ahead of `main`). Merge `feat/api-key-strategy` → `main` first if preferred.

### A1. Ship the preloaded documents inside the deployment

Today `chroma_db/` is gitignored and built on the server. On Vercel the filesystem is read-only, so
the index becomes a committed, read-only artifact:

1. **`scripts/export_index.py`** (runs locally, uses chromadb from dev requirements):
   - Reads the existing `chroma_db/` (274 chunks × 3072 dims, `gemini-embedding-001`).
   - Writes `backend/index/embeddings.npy` (float32, L2-normalised, ≈3.4 MB) and
     `backend/index/chunks.json` (`id`, `text`, `source` **basename only**, `page`).
   - Drops all other PDF metadata (msip labels, author, producer, absolute `/Users/...` paths),
     which also shrinks the metadata-poisoning surface.
   - Writes `backend/index/manifest.json` with SHA-256 of both files, the embedding model name and
     the chunk count.
2. **`backend/core/vectorstore.py` → `NumpyVectorStore`** exposing the same two methods RAGChain uses:
   `similarity_search(query, k)` and `similarity_search_by_vector(embedding, k)`, returning LangChain
   `Document`s. `RAGChain.retrieve_docs`, the tests and the fakes keep working unchanged.
   - Verifies the manifest hashes at load and refuses to start on a mismatch (tamper check).
   - Asserts the configured embedding model matches the manifest (prevents a silent model mismatch).
3. `backend/core/ingestion.py` stays as an offline, dev-only tool. Adding a PDF means: ingest
   locally → export → commit → redeploy. Visitors never trigger document embedding calls.

### A2. Keep redaction and security, adapted for serverless

| Control | Today | On Vercel |
|---|---|---|
| Prompt-injection blacklist | `SecurityManager.check_injection` | Unchanged; still runs before any LLM or embedding call |
| PII redaction | Presidio + `en_core_web_md` on non-stream answers only | **Unchanged model and entities.** Enforced on every path (see the fix below) |
| Passcode gate | Streamlit session only (client side of the backend) | **Server-side** (A3) |
| Backend isolation | Private Docker network + AWS security group | Public URL → session auth, rate limits, input limits (A3) |
| BYO Gemini key | `X-Gemini-API-Key` header | Unchanged; format-validated, never logged |
| Quota fallback | Friendly message | Unchanged; optional Groq fallback first (A5) |
| Secrets | `.env` on EC2 | Vercel Environment Variables (encrypted, never in the repo) |

**Fix the existing redaction gap (must ship with this work):**
- Today, streamed answers skip `redact_pii` and are cached unredacted (`chains.py` `caching_gen`).
  A later cache hit then returns them unredacted through the API.
- New behaviour: generate the full answer → `redact_pii` → cache the **redacted** text → stream the
  redacted text to the client in chunks.
- As defence in depth, cache reads are redacted again before returning (~50–100 ms).
- Remove the `PII_REDACTION_ENABLED=false` escape hatch in production: if `VERCEL_ENV=production`,
  redaction is forced on.

**Serverless adjustments for the security stack:**
- Presidio's `tldextract` writes a cache to `~/.cache`, which is read-only on Vercel → set
  `TLDEXTRACT_CACHE=/tmp/tldextract`. Also set `HF_HOME=/tmp/hf`.
- FlashRank downloads its model if it's missing → commit
  `flashrank_models/ms-marco-TinyBERT-L-2-v2` (≈4.8 MB). Un-ignore it, delete the `__MACOSX` junk,
  and resolve `cache_dir` relative to the package rather than the working directory.
- The `SecurityManager` fallback to the default Presidio engine (which loads `en_core_web_lg`) becomes
  a hard failure in production: lg isn't installed and would exceed the limits anyway.

### A3. Replace the network perimeter (the backend is now public)

1. **Server-side passcode → signed session**
   - `POST /api/auth {passcode}` compares against `DEMO_PASSCODE` with `hmac.compare_digest`.
   - On success it returns a token signed with `SESSION_SECRET` (itsdangerous, 12 h expiry):
     - as an `HttpOnly; Secure; SameSite=Strict` cookie for the React app;
     - also accepted as `Authorization: Bearer` for the interim Streamlit client.
   - Failed attempts are rate limited (5 per 15 min per IP).
2. **Auth dependency** (`require_session`) on every `/api/chat*` route. Unauthenticated → 401.
3. **Rate limits** (Upstash Redis free tier, fixed windows):
   - 20 questions/hour per session, 60/day per IP, and a global daily cap sized to the Gemini
     free quota (e.g. 300 questions).
   - If Redis is unreachable, fall back to a per-instance in-memory limiter, never to no limit.
4. **Input limits:** prompt `max_length=1000`, `conversation_id` must be a UUID, request body capped.
5. **No leaked internals:** replace `HTTPException(500, detail=str(e))` in `main.py` with a generic
   message plus a server-side log. Wrap the `stream=True` branch, which currently has no `try`.
6. **Hide the API docs:** disable `/docs` and `/openapi.json` in production.
7. **No CORS:** the React app will be same-origin, and Streamlit calls server-to-server, so no CORS
   middleware is added.
8. **Security headers** in `vercel.json`: HSTS, `X-Content-Type-Options`, `Referrer-Policy`,
   `X-Frame-Options: DENY`.
9. **Static greeting:** `/api/chat/greeting` returns static text, removing an unauthenticated LLM call.

### A4. Semantic cache → Upstash Redis

SQLite can't persist on Vercel. Keep the `SemanticCache.get/set` interface so `RAGChain` is untouched:
- Store up to 300 recent entries: a truncated, renormalised 768-dim float16 query embedding
  (`gemini-embedding-001` supports Matryoshka truncation) plus the **redacted** response JSON.
- Lookup fetches about 450 KB, computes cosine similarity in NumPy, and uses threshold 0.95.
  Re-check the threshold against truncated vectors with a small set of paraphrase and near-miss pairs.
- Eviction: trim the list to 300 entries on write, with a 30-day TTL.
- On any Redis error the request continues as a cache miss, as it does today.

### A5. Fit the free LLM quota

- Query rewrites go from 5 to 2 (`REWRITE_COUNT` env, default 2), so each question costs about
  4 Gemini calls instead of 8–9.
- **Optional Groq fallback:** on Gemini `ResourceExhausted`, generate with Groq (Llama 3.3 70B,
  free tier).
  - Embeddings stay on Gemini (the index is tied to `gemini-embedding-001`).
  - If the embedding quota itself is exhausted, show the existing BYO-key message.
  - The fallback answer still goes through the same redaction.
- Keep the Google AI Studio key on a project with **no billing account**, so the key can't incur charges.

### A6. Project layout and config

```text
api/index.py               # from backend.main import app  (Vercel entrypoint)
backend/main.py            # routes under /api, auth + rate-limit dependencies
backend/core/vectorstore.py
backend/core/auth.py       # passcode check, session signing, rate limits
backend/index/             # embeddings.npy, chunks.json, manifest.json (committed)
flashrank_models/ms-marco-TinyBERT-L-2-v2/   (committed)
requirements.txt           # slim runtime only, versions pinned to what passes tests
requirements-dev.txt       # -r requirements.txt + chromadb, langchain-community, pypdf, pytest
frontend/requirements.txt  # streamlit + requests (interim Streamlit host only)
.python-version            # 3.12
vercel.json
```

`vercel.json` (sketch):
```json
{
  "regions": ["syd1"],
  "functions": {
    "api/index.py": {
      "maxDuration": 60,
      "excludeFiles": "{tests,data,chroma_db,frontend,web,scripts,evals}/**"
    }
  },
  "rewrites": [{ "source": "/api/(.*)", "destination": "/api/index" }],
  "headers": [{ "source": "/(.*)", "headers": [
    { "key": "Strict-Transport-Security", "value": "max-age=63072000; includeSubDomains" },
    { "key": "X-Content-Type-Options", "value": "nosniff" },
    { "key": "X-Frame-Options", "value": "DENY" },
    { "key": "Referrer-Policy", "value": "strict-origin-when-cross-origin" }
  ]}]
}
```

Vercel environment variables:
- **Required:** `GOOGLE_API_KEY`, `DEMO_PASSCODE`, `SESSION_SECRET` (32+ random bytes).
- **Upstash:** `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`.
- **Optional:** `GROQ_API_KEY`, `LANGCHAIN_API_KEY`.
- **Serverless paths:** `TLDEXTRACT_CACHE=/tmp/tldextract`, `HF_HOME=/tmp/hf`.

Pin the LangChain packages to the versions that pass the test suite. An unpinned resolve pulled
`langchain-core` 1.x, which differs from the current 0.3 line.

### A7. Tests and verification

- **Existing suites must stay green:** unit, integration, e2e, security, hallucination.
  `test_splitter_to_embeddings_contract.py` still uses Chroma, so it runs from `requirements-dev.txt`.
- **New tests:**
  - `NumpyVectorStore` returns the same top-k as Chroma on 10 sample queries (real index).
  - The manifest hash mismatch blocks startup.
  - The streaming path returns redacted text, and the cache stores only redacted text.
  - `/api/chat` without a session returns 401; a wrong passcode returns 401 and is rate limited.
  - Rate limits trigger and the Redis-down fallback still limits.
  - 500 responses contain no exception text or env values (extends `test_env_secret_leakage`).
  - The production flag forces redaction on.
- **Deployment checks:**
  - `vercel build` locally; confirm the bundle size in the build output is under 500 MB.
  - Preview deployment: cold-start time, warm latency, memory in the function logs.
  - Golden questions: one per PDF; each answer must cite the right file and page.
  - PII probe: ask for a named official's contact details and confirm redaction is applied.
- **Interim:** set `CHATGPI_API_BASE_URL` to the Vercel preview URL and have `FastAPIChatService`
  send the bearer token. This exercises the new backend with the existing Streamlit UI, so the
  backend is proven before the React work starts.

---

## Part B — Streamlit → React

### B1. Stack and placement

- **Vite + React + TypeScript** in `web/`, built to static files and served by the same Vercel project.
  Same origin as `/api`, so there's no CORS and the HttpOnly cookie works.
- Not Next.js: the backend is Python, so Next's server features would sit unused.
- Dependencies kept small:
  - `react-markdown` + `rehype-sanitize`: answers render as sanitised Markdown.
  - Tailwind or plain CSS: port `frontend/styles/theme.css`.
  - No state library: `useReducer` + context.
- Vercel build: `installCommand: cd web && npm ci`, `buildCommand: cd web && npm run build`,
  `outputDirectory: web/dist`.

### B2. API contract (provided by Part A)

| Endpoint | Purpose |
|---|---|
| `POST /api/auth {passcode}` | Sets the session cookie; 401 on a wrong passcode |
| `POST /api/chat {prompt, conversation_id}` | Returns `{answer, citations[{source,page}], metadata{quota_exceeded,user_key_used}}` |
| `POST /api/chat/stream` | Server-sent events: `token`, `citations`, `meta`, `done`, `error` (already-redacted text) |
| `GET /api/chat/greeting` | Static greeting |
| `GET /api/health` | Liveness check, doesn't load the RAG chain |

Types live in `web/src/api/types.ts`. Any 401 sends the user back to the passcode screen.

### B3. Component map

| Streamlit (today) | React |
|---|---|
| `app.py::_passcode_gate` | `PasscodeScreen`: calls `/api/auth`; no passcode in the bundle |
| `components/header.py` | `Header` |
| `components/sidebar.py` | `Sidebar`: New chat, history (max 8), status, Settings (BYO key, Clear). Mobile: slide-in drawer |
| `components/chat_thread.py` | `ChatThread`, `Message`, `Citations` (collapsible "Sources", file + page) |
| `components/composer.py` | `Composer`: Enter to send, disabled while loading, `maxLength=1000` to match the backend |
| `components/loading.py` + `state.py` messages | `LoadingIndicator`: rotating "Analyzing policy documents…" messages, plus a cold-start notice after 5 s |
| `utils/state.py` (history, switch, new chat) | `useChat` reducer; history in `sessionStorage` |
| Quota warning in `handle_user_prompt` | `QuotaBanner` when `quota_exceeded && !user_key_used` |
| Mode selector (mock / local_rag / api) | Removed in production. `VITE_USE_MOCK=true` swaps in a mock client for UI work without the backend |
| `services/chat_service.py` | `web/src/api/client.ts` (`fetch`, `credentials: 'same-origin'`, SSE reader) |

### B4. Frontend security

- **Nothing secret in the bundle:** `VITE_*` variables are public by design, and the passcode check
  stays on the server.
- **LLM output is untrusted:** render with `react-markdown` + `rehype-sanitize`; never
  `dangerouslySetInnerHTML`. Citation strings are plain text.
- **BYO Gemini key:**
  - Kept in `sessionStorage` only and cleared on tab close.
  - Sent only in `X-Gemini-API-Key` to `/api/*`, never logged or put in URLs.
  - A visible "Clear key" button.
- **CSP** in `vercel.json`: `default-src 'self'; connect-src 'self'; script-src 'self';
  style-src 'self' 'unsafe-inline'; frame-ancestors 'none'`.
- **Client limits as UX only:** the same limits are enforced server-side. On a rate-limit 429, show
  "try again in N minutes".

### B5. Tests

- **Vitest + React Testing Library:**
  - The passcode flow (success, wrong passcode, 401 mid-session).
  - Citations render.
  - The quota banner shows.
  - An answer containing `<script>` or `<img onerror>` renders inert.
  - The BYO key is stored in `sessionStorage` and sent in the header.
- **One Playwright smoke test** against the preview deployment: passcode → ask the cyber-policy
  golden question → see an answer and a `NSW-Cyber-Security-Policy-2023-2024.pdf` citation.
- Keep `pytest tests/` green; the backend tests don't change for Part B.

### B6. Cutover and cleanup

1. Deploy to a Vercel preview → run the golden questions and the smoke test.
2. Add `chat-gpi.com` to the Vercel project and update DNS at the registrar or Route 53.
   Vercel issues the certificate.
3. Watch for 2–3 days, then stop the EC2 instance, release any Elastic IP and check that the AWS bill
   is $0. If the domain or hosted zone is on Route 53, those still bill separately.
4. Remove or archive the old stack:
   - `frontend/` (Streamlit) and `Dockerfile.prod` / `supervisord.conf`.
   - Optionally `docker-compose.yml` for local backend dev only, with port 8000 bound to `127.0.0.1`.
5. Update `README.md` (architecture, live link, cost, the accurate redaction claim that it applies to
   **answers**), `CLAUDE.md` and `AWS_DEPLOYMENT.md`. Add a short `VERCEL_DEPLOYMENT.md`.

### Risks

| Risk | Mitigation |
|---|---|
| Bundle creeps past 500 MB as dependencies update | Pinned versions; CI step fails if `vercel build` output > 450 MB |
| Cold start ~5–10 s (spaCy md) | UI cold-start notice; Fluid compute reuses warm instances |
| Gemini free quota exhausted by visitors | Passcode + 3-level rate limits + global cap + Groq fallback + BYO key |
| Free-tier Gemini prompts may be used by Google | Public documents only; note in README/UI |
| Vercel Hobby is for non-commercial use | Fine for a portfolio demo; move to Pro if it becomes commercial |
| Semantic cache threshold behaves differently on 768-dim vectors | Calibrate with paraphrase / near-miss pairs before enabling |
