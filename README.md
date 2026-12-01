# Gov-Policy-Insight 🏛️

A production-ready RAG (Retrieval-Augmented Generation) application for analysing NSW Government policy documents. It focuses on grounded answers with page-level citations, PII safety, and running a public demo for close to $0.

**[Live Demo](https://chat-gpi.com)** — demo passcode: `nsw-policy-demo`

> The live demo currently runs on AWS EC2 while it moves to Vercel. The backend in this repo is ready for Vercel's free Hobby plan; see [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md).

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

- **Hosting:** [Vercel](https://vercel.com) (serverless FastAPI backend, free Hobby plan); Docker Compose for local or self-hosted runs
- **Interface:** [Streamlit](https://streamlit.io/) (a React frontend is planned, see [VERCEL_MIGRATION_PLAN.md](VERCEL_MIGRATION_PLAN.md))
- **API Framework:** [FastAPI](https://fastapi.tiangolo.com/)
- **Orchestration:** [LangChain](https://www.langchain.com/)
- **LLM / Embeddings:** Google Gemini Flash and `gemini-embedding-001`, with optional [Groq](https://groq.com) fallback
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

More detail in [RAG_ARCHITECTURE.md](RAG_ARCHITECTURE.md).

## 📂 Project Structure

```text
gov-policy-insight/
├── api/index.py         # Vercel entrypoint (exposes the FastAPI app)
├── backend/
│   ├── main.py          # API routes (/api/*), auth and rate-limit dependencies
│   ├── index/           # Preloaded document index (embeddings, chunks, manifest)
│   └── core/            # RAG chain, vector store, security, auth, cache, fallback LLM
├── frontend/            # Streamlit application
├── flashrank_models/    # Re-ranker model (shipped with the backend)
├── data/                # Source PDFs (public policies)
├── scripts/             # Index export, audit and utility scripts
├── tests/               # Unit, integration, e2e, security and hallucination tests
├── vercel.json          # Vercel function, routing and security-header config
└── docker-compose.yml   # Local/self-hosted backend + frontend
```

## 🚦 Getting Started

### 1. Prerequisites
- Python 3.10+ (Vercel runs 3.12)
- A [Google AI Studio API key](https://aistudio.google.com/app/apikey). Create it in a project **without a billing account** to stay on the free tier, where the key can't incur charges.

### 2. Local Setup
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

3. **Install dependencies** (backend, Streamlit, ingestion and test tools):
   ```bash
   pip install -r requirements-dev.txt
   ```
   `requirements.txt` holds only the backend runtime that Vercel installs; keep it slim (500 MB bundle limit).

4. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # Edit .env and set GOOGLE_API_KEY
   ```
   The policy documents are already indexed, so no ingestion step is needed.

### 3. Running the Application

**Terminal 1 (Backend):**
```bash
uvicorn backend.main:app --reload --port 8000
```

**Terminal 2 (Frontend):**
```bash
CHATGPI_API_BASE_URL=http://localhost:8000 streamlit run frontend/app.py
```

Open http://localhost:8501 and enter the passcode (`nsw-policy-demo` unless `DEMO_PASSCODE` is set). The backend checks the passcode and issues a session.

---

## 🐳 Running with Docker

```bash
docker-compose up --build
```
- **UI:** http://localhost:8501
- **API Docs:** http://localhost:8000/api/docs (the backend port is published to `127.0.0.1` only)

---

## ☁️ Deployment (Vercel, ~$0/month)

The FastAPI backend runs as a single Vercel Python function. Everything it needs ships in the deployment (about 410 MB of the 500 MB limit): the document index, the re-ranker model and the PII model.

| Service | Purpose | Cost |
|---|---|---|
| Vercel Hobby | Backend hosting | Free (non-commercial) |
| Google AI Studio | Gemini answers and query embeddings | Free tier |
| Upstash Redis | Semantic cache and rate limits | Free tier |
| Groq *(optional)* | Fallback LLM when the Gemini quota runs out | Free tier |

Step-by-step setup, required environment variables and smoke tests are in **[VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md)**. The previous AWS EC2 + Nginx setup is documented in [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md).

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
1. Open the app and enter the demo passcode.
2. Type a policy question (e.g. *"What are the cyber incident reporting requirements for NSW agencies?"*).
3. Read the answer with its **Sources** (document and page).
4. If the demo's daily quota is used up, add your own Gemini key under **Settings** in the sidebar. It's kept only for your browser session.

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

```bash
pytest tests/
```

The suite uses stubbed LLMs and needs no API key. It covers unit, integration, end-to-end, security (auth, rate limits, redaction on every path, prompt injection, index tampering, secret leakage) and hallucination checks (citations, faithfulness). Run one category with, for example, `pytest tests/security/`.

---
*Designed for enterprise and government standards, prioritising security, grounded answers and low running costs.*
