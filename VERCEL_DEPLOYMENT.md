# Deploying the backend to Vercel (free Hobby plan)

The FastAPI backend runs as one Vercel Python function (`api/index.py`). The 5 NSW policy
PDFs ship pre-embedded in `backend/index/`, so visitors never trigger document processing.

## 1. Prerequisites (all free)

| Service | What for | Notes |
|---|---|---|
| [Vercel](https://vercel.com) Hobby | Hosts the backend | Non-commercial use; a portfolio demo qualifies |
| [Google AI Studio](https://aistudio.google.com/app/apikey) key | Gemini answers + query embeddings | Create it in a project with **no billing account** so it can't incur charges |
| [Upstash Redis](https://upstash.com) | Semantic cache + rate limits | Free tier; create a database in the Sydney region |
| [Groq](https://console.groq.com) key *(optional)* | Fallback LLM when Gemini's quota runs out | Free tier |

## 2. Environment variables (Vercel → Project → Settings → Environment Variables)

| Variable | Required | Value |
|---|---|---|
| `GOOGLE_API_KEY` | Yes | AI Studio key |
| `DEMO_PASSCODE` | Yes | The passcode visitors type |
| `SESSION_SECRET` | Yes | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN` | Strongly recommended | From the Upstash console. Without them the cache is off and rate limits are per instance |
| `GROQ_API_KEY` | Optional | Enables the free fallback LLM |
| `TLDEXTRACT_CACHE` | Yes | `/tmp/tldextract` (Presidio dependency; the default cache path is read-only) |
| `HF_HOME` | Yes | `/tmp/hf` |
| `REWRITE_COUNT`, `RATE_LIMIT_*`, `CACHE_THRESHOLD` | Optional | Defaults: 2, 20/h per session, 60/day per IP, 300/day overall, 0.95 |

Never set `PII_REDACTION_ENABLED=false` expecting it to apply: redaction is forced on when
`VERCEL_ENV=production`, and the backend refuses to start without `SESSION_SECRET` and
`DEMO_PASSCODE`.

## 3. Deploy

1. Import the GitHub repo in Vercel (Add New → Project). Framework preset: **Other**.
   `vercel.json` and `.python-version` (3.12) configure the rest.
2. Add the environment variables above (Production and Preview).
3. Deploy. In the build log, check that the function bundle is under the 500 MB limit
   (measured at ~410 MB).
4. Smoke test the preview URL:

```bash
curl https://<your-app>.vercel.app/api/health
```

```bash
curl -X POST https://<your-app>.vercel.app/api/auth -H 'content-type: application/json' -d '{"passcode":"<DEMO_PASSCODE>"}'
```

Then send a question with the returned token:

```bash
curl -X POST https://<your-app>.vercel.app/api/chat -H 'content-type: application/json' -H 'Authorization: Bearer <token>' -d '{"prompt":"What are the cyber incident reporting requirements for NSW agencies?","conversation_id":"6f1c2b9e-3a4d-4e5f-8a7b-9c0d1e2f3a4b"}'
```

The first request after idle takes ~5–10 s while the PII model loads.

## 4. Point the Streamlit UI at it (until the React frontend replaces it)

Set `CHATGPI_API_BASE_URL=https://<your-app>.vercel.app` wherever Streamlit runs (locally,
on the EC2 box, or Streamlit Community Cloud with `frontend/app.py` as the entrypoint and
`frontend/requirements.txt` as its dependencies). Streamlit sends the passcode to
`/api/auth` and uses the returned session token for every question.

## Updating the documents

```bash
python backend/core/ingestion.py
```

```bash
python scripts/export_index.py
```

Commit `backend/index/` and redeploy. The backend verifies the index hashes at startup and
refuses to run on a mismatch.

## API

| Route | Auth | Purpose |
|---|---|---|
| `GET /api/health` | — | Liveness, doesn't load the RAG chain |
| `POST /api/auth` | — | `{passcode}` → session cookie (HttpOnly, SameSite=Strict) + token; 5 attempts / 15 min per IP |
| `POST /api/logout` | — | Clears the cookie |
| `POST /api/chat` | Session | `{prompt ≤1000 chars, conversation_id (UUID)}` → `{answer, citations, metadata}` |
| `POST /api/chat/stream` | Session | Same input; server-sent events `citations`, `token`, `meta`, `done`, `error` |
| `GET /api/chat/greeting` | — | Static greeting |

Optional `X-Gemini-API-Key` header lets visitors use their own key. `/api/docs` is available
outside production only.
