# Gov-Policy-Insight 🏛️

A production-ready RAG (Retrieval-Augmented Generation) application for analysing NSW Government policy documents. It focuses on grounded answers with page-level citations, PII safety, and running a public demo for close to $0.

**[Live Demo](https://chat-gpi.com)** — demo passcode: `nsw-policy-demo`

The live demo runs entirely on Vercel's free Hobby plan: a React frontend and a FastAPI backend in one project.

![chatGPI answering a question about NSW cyber incident reporting, with citation chips and a list of sources](docs/images/chatgpi-answer.jpg)

**Architecture and design decisions:** [RAG_ARCHITECTURE.md](RAG_ARCHITECTURE.md) · **Cost and abuse controls:** [API_KEY_STRATEGY.md](API_KEY_STRATEGY.md) · **Deployment:** [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md)

## 🚀 Overview

Ask questions about public policy documents and get accurate, cited answers. Beyond a standard proof of concept, the system includes:

- **Preloaded policy library**: 5 NSW policies, pre-embedded and shipped with the backend, so the demo answers from the first question without any setup.
- **Grounded, cited answers**: every answer cites `[Source, Page X]` and says so when the documents don't cover the question.
- **PII redaction**: Microsoft Presidio redacts names, emails, phone numbers, locations and more from every answer before it is cached or returned, including streamed answers.
- **Public-demo security**: server-side passcode, signed sessions, per-session/IP/global rate limits, prompt-injection checks and input limits.
- **Retrieval quality**: multi-query rewriting, parallel retrieval and FlashRank cross-encoder re-ranking.
- **Cost controls**: semantic caching, a free fallback LLM (Groq) when the Gemini quota runs out, and an optional bring-your-own Gemini key.

## 📚 Preloaded Documents

| Policy | Chunks |
|---|---|
| NSW Cyber Security Policy 2023–2024 | 108 |
| Risk Management Policy 2023 | 73 |
| Guide to the State Environmental Planning Policy (Transport and Infrastructure) 2021 | 53 |
| NSW Climate Change Policy Framework | 27 |
| The Cabinet Office and Premier's Department Legislative Compliance Framework (March 2023) | 13 |

The 274 chunks and their Gemini embeddings live in `backend/index/`, with a SHA-256 manifest that the backend checks at startup. To add documents, see [Updating the Documents](#-updating-the-documents).

## 🛠️ Tech Stack

- **Hosting:** [Vercel](https://vercel.com) (React frontend + serverless FastAPI backend, free Hobby plan)
- **Interface:** [React](https://react.dev/) + [Vite](https://vite.dev/) + TypeScript (`web/`); the original [Streamlit](https://streamlit.io/) UI is kept in `frontend/` for local use
- **API Framework:** [FastAPI](https://fastapi.tiangolo.com/)
- **Orchestration:** [LangChain](https://www.langchain.com/)
- **LLM / Embeddings:** Google Gemini Flash-Lite (`gemini-flash-lite-latest`) and `gemini-embedding-001`, with optional [Groq](https://groq.com) fallback
- **Vector Search:** NumPy exact search over a pre-built index (built locally with [ChromaDB](https://www.trychroma.com/))
- **Reranker:** [FlashRank](https://github.com/PrithivirajDamodaran/FlashRank) (`ms-marco-TinyBERT-L-2-v2`)
- **PII Redaction:** Microsoft Presidio with spaCy `en_core_web_md`
- **Cache & Rate Limits:** [Upstash Redis](https://upstash.com) (free tier); SQLite when running locally

## 🧭 How a Question Is Answered

1. **Injection check**: blocks known prompt-injection phrases before any LLM call.
2. **Embedding**: the question is embedded once with `gemini-embedding-001`.
3. **Semantic cache**: a near-identical earlier question (cosine ≥ 0.95) returns the cached, redacted answer.
4. **Query rewriting**: the LLM writes 2 alternative phrasings to widen retrieval.
5. **Parallel retrieval**: top 5 chunks per phrasing from the preloaded index.
6. **Re-ranking**: FlashRank re-scores the candidates; the best 5 go to the LLM.
7. **Generation**: Gemini answers only from that context, with citations. If the Gemini quota is exhausted, Groq answers instead, if configured.
8. **PII redaction**: Presidio redacts the full answer.
9. **Cache and respond**: the redacted answer is cached and returned, or streamed word by word.

Design decisions, the security model and the request sequence are in [RAG_ARCHITECTURE.md](RAG_ARCHITECTURE.md).

## 📂 Project Structure

```text
gov-policy-insight/
├── web/                 # React frontend (Vite + TypeScript), served by Vercel
│   └── src/             # Components, API client, chat state, styles, tests
├── api/index.py         # Vercel entrypoint (exposes the FastAPI app)
├── backend/
│   ├── main.py          # API routes (/api/*), auth and rate-limit dependencies
│   ├── index/           # Preloaded document index (embeddings, chunks, manifest)
│   └── core/            # RAG chain, vector store, security, auth, cache, fallback LLM
├── frontend/            # Original Streamlit UI (local use only)
├── flashrank_models/    # Re-ranker model (shipped with the backend)
├── data/                # Source PDFs (public policies)
├── scripts/             # Index export, audit and utility scripts
├── tests/               # Unit, integration, e2e, security and hallucination tests
├── vercel.json          # Vercel build, function, routing and security-header config
└── docker-compose.yml   # Self-hosted backend + Streamlit UI
```

## 🚦 Getting Started

You run two processes locally: the **FastAPI backend** on port 8000 and the **React frontend** on port 5173. The frontend's dev server forwards `/api` to the backend, so everything works on one address, just like on Vercel.

### 1. Prerequisites
- **Python 3.10+** (3.12 recommended; Vercel uses 3.12)
- **Node.js 20.19+ or 22.12+** (for the React frontend)
- A **[Google AI Studio API key](https://aistudio.google.com/app/apikey)**. Create it in a project **without a billing account** to stay on the free tier, where the key can't incur charges.

### 2. Set up the backend
1. **Clone the repository:**
   ```bash
   git clone https://github.com/RumethH/Gov-Policy-Insight.git
   cd Gov-Policy-Insight
   ```

2. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows use `.venv\Scripts\activate`
   ```

3. **Install the Python dependencies** (backend, ingestion tools, tests and the optional Streamlit UI):
   ```bash
   pip install -r requirements-dev.txt
   ```
   `requirements.txt` holds only the backend runtime that Vercel installs. Keep it slim: the Vercel bundle limit is 500 MB.

4. **Configure environment variables:**
   ```bash
   cp .env.example .env
   ```
   Then edit `.env` and set `GOOGLE_API_KEY`. Nothing else is required locally:

   | Variable | Locally | Notes |
   |---|---|---|
   | `GOOGLE_API_KEY` | **Required** | Gemini answers and query embeddings |
   | `DEMO_PASSCODE` | Optional | Defaults to `nsw-policy-demo` |
   | `SESSION_SECRET` | Optional | A random one is generated per run, so a backend restart logs you out |
   | `UPSTASH_REDIS_REST_URL` / `_TOKEN` | Optional | Without them, the cache uses SQLite (`CACHE_DB_PATH`) and rate limits are kept in memory |
   | `GROQ_API_KEY` | Optional | Free fallback model when Gemini's quota runs out |

   The policy documents are already indexed in `backend/index/`, so there's no ingestion step.

### 3. Set up the frontend
```bash
npm --prefix web install
```

### 4. Run it
**Terminal 1 (backend):**
```bash
uvicorn backend.main:app --reload --port 8000
```

**Terminal 2 (frontend):**
```bash
npm --prefix web run dev
```

Open **http://localhost:5173** and enter the passcode (`nsw-policy-demo` unless you set `DEMO_PASSCODE`). The backend checks it and sets a session cookie. Interactive API docs are at http://localhost:8000/api/docs (they're disabled in production).

### Other ways to run the frontend
- **Without the backend or an API key:** mock answers, useful for UI work. The mock passcode is `nsw-policy-demo`.
  ```bash
  VITE_USE_MOCK=true npm --prefix web run dev
  ```
- **Against the live Vercel API** instead of a local backend (uses the deployed demo's quota):
  ```bash
  VITE_API_PROXY=https://chat-gpi.com npm --prefix web run dev
  ```
- **The original Streamlit UI**, with the backend running:
  ```bash
  CHATGPI_API_BASE_URL=http://localhost:8000 streamlit run frontend/app.py
  ```
  Then open http://localhost:8501.

### Troubleshooting
- **Every question says "Something went wrong":** the backend terminal usually shows why. `API_KEY_INVALID` means Gemini rejected `GOOGLE_API_KEY`: create a new key and restart the backend.
- **"The demo has reached its free AI usage limit":** the key's free quota is used up for now. Wait a minute, set `GROQ_API_KEY` for a fallback model, or use another key.
- **Logged out after restarting the backend:** expected without a fixed `SESSION_SECRET` in `.env`.
- **`npm` errors about the Node version:** install Node.js 20.19+ or 22.12+.

---

## 🐳 Running with Docker

Docker Compose runs the backend with the original Streamlit UI (not the React app):

```bash
docker-compose up --build
```
- **UI:** http://localhost:8501
- **API Docs:** http://localhost:8000/api/docs (the backend port is published to `127.0.0.1` only)

---

## ☁️ Deployment (Vercel, ~$0/month)

One Vercel project serves both parts. Vercel builds the React app from `web/` as static files, and runs the FastAPI backend as a single Python function under `/api`. Everything the backend needs ships in the deployment (about 410 MB of the 500 MB limit): the document index, the re-ranker model and the PII model. Pushing to `main` deploys to production automatically.

| Service | Purpose | Cost |
|---|---|---|
| Vercel Hobby | Frontend and backend hosting, HTTPS, custom domain | Free (non-commercial) |
| Google AI Studio | Gemini answers and query embeddings | Free tier |
| Upstash Redis | Semantic cache and rate limits | Free tier |
| Groq *(optional)* | Fallback LLM when the Gemini quota runs out | Free tier |

Step-by-step setup, required environment variables and smoke tests are in **[VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md)**. The previous AWS EC2 + Nginx setup is kept for reference in [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md).

### 🛡️ Security Model

The backend is publicly reachable on Vercel, so its protections live in the application:

1. **Server-side passcode gate:** `POST /api/auth` checks the passcode and issues an HMAC-signed 12-hour session (HttpOnly, `SameSite=Strict` cookie, or a Bearer token for server-side clients). Every chat route requires it.
2. **Rate limits:** 20 questions per hour per session, 60 per day per IP, 300 per day for the whole demo, and 5 passcode attempts per 15 minutes per IP. All are configurable.
3. **PII redaction on every path:** answers are redacted before they're cached, returned or streamed. Cached answers are redacted again on the way out, and redaction can't be turned off in production.
4. **Prompt-injection screening** before any LLM or embedding call.
5. **Input limits:** questions up to 1,000 characters, UUID conversation IDs and a 16 KB request cap.
6. **No internal details in errors:** server errors return a generic message, and the API docs are disabled in production.
7. **Index integrity:** the backend refuses to start if the shipped index doesn't match its SHA-256 manifest or embedding model.
8. **Secrets** live in Vercel environment variables, never in the repository. The backend won't start in production without `SESSION_SECRET` and `DEMO_PASSCODE`.

> **Note on PII:** redaction applies to the **answers** the system returns. Questions are sent to the LLM as typed, so visitors shouldn't enter personal information.

---

## 📖 Usage Guide

### Using the Web Interface
1. Open the app and enter the demo passcode. The eye button shows what you've typed.
2. Pick a suggested question or type your own (e.g. *"What are the cyber incident reporting requirements for NSW agencies?"*). The answer streams in with citation chips; open **Sources** for the document and page list.
3. Open the sidebar with the panel button at the top left to see recent conversations, start a new chat, open **Settings** or sign out. Conversations are kept only in your browser tab.
4. If the demo's free AI allowance is used up, add your own Gemini key under **Settings**. It's kept only for that browser tab.

### Using the API
All routes are under `/api`.

1. **Get a session:**
   ```bash
   curl -X POST http://localhost:8000/api/auth -H 'content-type: application/json' -d '{"passcode": "nsw-policy-demo"}'
   ```
2. **Ask a question** with the returned token:
   ```bash
   curl -X POST http://localhost:8000/api/chat -H 'content-type: application/json' -H 'Authorization: Bearer <token>' -d '{"prompt": "What are the cyber incident reporting requirements for NSW agencies?", "conversation_id": "6f1c2b9e-3a4d-4e5f-8a7b-9c0d1e2f3a4b"}'
   ```

| Route | Auth | Purpose |
|---|---|---|
| `GET /api/health` | — | Liveness check |
| `POST /api/auth` | — | Passcode → session cookie and token |
| `POST /api/chat` | Session | Answer with citations |
| `POST /api/chat/stream` | Session | Server-sent events: `citations`, `token`, `meta`, `done` |
| `GET /api/chat/greeting` | — | Welcome message |

An optional `X-Gemini-API-Key` header uses the caller's own Gemini key for that request.

---

## 🔄 Updating the Documents

1. Add or remove PDFs in `data/`.
2. Rebuild the local ChromaDB index (embeds in batches to respect free-tier rate limits):
   ```bash
   python backend/core/ingestion.py
   ```
3. Export it to the shipped index:
   ```bash
   python scripts/export_index.py
   ```
4. Commit `backend/index/` and redeploy.

---

## 🧪 Running Tests

**Backend:**
```bash
pytest tests/
```
Uses stubbed LLMs and needs no API key. Covers unit, integration, end-to-end, security (auth, rate limits, redaction on every path, prompt injection, index tampering, secret leakage) and hallucination checks (citations, faithfulness). Run one category with, for example, `pytest tests/security/`.

**Frontend:**
```bash
npm --prefix web test
```
Vitest + Testing Library: the passcode flow, session expiry, streaming, citation chips, sanitising model output, the collapsible sidebar and the own-key setting. `npm --prefix web run build` type-checks and builds the production bundle.

---
*Designed for enterprise and government standards, prioritising security, grounded answers and low running costs.*
