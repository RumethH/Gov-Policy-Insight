# Deploying to Vercel (free Hobby plan)

One Vercel project serves the whole app:
- **Frontend:** Vercel builds the React app in `web/` and serves `web/dist` as static files.
- **Backend:** the FastAPI app runs as a single Python function (`api/index.py`). `vercel.json` routes `/api/*` to it.

The 5 NSW policy PDFs ship pre-embedded in `backend/index/`, so visitors never trigger document processing. Pushes to `main` deploy to production automatically; other branches get protected preview deployments.

## 1. Prerequisites (all free)

| Service | What for | Notes |
|---|---|---|
| [Vercel](https://vercel.com) Hobby | Hosts the frontend and backend | Non-commercial use; a portfolio demo qualifies |
| [Google AI Studio](https://aistudio.google.com/app/apikey) key | Gemini answers and query embeddings | Create it in a project with **no billing account**, so it can't incur charges |
| [Upstash Redis](https://upstash.com) | Semantic cache and rate limits | Free tier; pick the region closest to your Vercel region |
| [Groq](https://console.groq.com) key *(optional)* | Fallback model when Gemini's quota runs out | Free tier |

## 2. Environment variables

Set these in Vercel → Project → Settings → Environment Variables, for Production and Preview.

| Variable | Required | Value |
|---|---|---|
| `GOOGLE_API_KEY` | Yes | AI Studio key |
| `DEMO_PASSCODE` | Yes | The passcode visitors type |
| `SESSION_SECRET` | Yes | 32+ random characters, e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN` | Strongly recommended | From the Upstash console. Without them the cache is off and rate limits are per instance |
| `TLDEXTRACT_CACHE` | Yes | `/tmp/tldextract` (a Presidio dependency; the default cache path is read-only) |
| `HF_HOME` | Yes | `/tmp/hf` |
| `GROQ_API_KEY` | Optional | Enables the free fallback model |
| `GEMINI_MODEL` | Optional | Defaults to `gemini-flash-lite-latest` |
| `REWRITE_COUNT`, `RATE_LIMIT_*`, `CACHE_THRESHOLD`, `*_DEADLINE_SECONDS` | Optional | Defaults: 2 rewrites; 20/hour per session, 60/day per IP, 300/day overall; 0.95; 8 s embed, 8 s rewrite, 30 s answer |

In production (`VERCEL_ENV=production`):
- PII redaction is forced on, whatever `PII_REDACTION_ENABLED` says.
- The backend refuses to start without `SESSION_SECRET` and `DEMO_PASSCODE`.

## 3. Deploy

1. In Vercel, choose **Add New → Project** and import the GitHub repository. Set **Framework Preset** to **Other**; `vercel.json` (install, build and output settings, routes, headers) and `.python-version` (3.12) configure the rest.
2. Add the environment variables above.
3. Deploy. Check the build log for two things: the web build succeeds, and the Python function bundle is under the 500 MB limit (it measures about 410 MB).

The Vercel CLI works too:
```bash
npm install --global vercel
```

```bash
vercel link
```

```bash
vercel deploy --prod
```

## 4. Custom domain

1. In Vercel → Project → Settings → Domains, add `example.com` and `www.example.com`.
2. At your DNS provider, create the records Vercel shows: an `A` record for the apex domain, and a `CNAME` for `www`.
3. Vercel verifies the domain and issues HTTPS certificates automatically. If a certificate hasn't appeared a few minutes after verification, run `vercel certs issue example.com www.example.com`.
4. Optionally, set `www` to redirect to the apex domain, so visitors only log in once.

## 5. Smoke test

```bash
curl https://<your-domain>/api/health
```

```bash
curl -c cookies.txt -X POST https://<your-domain>/api/auth -H 'content-type: application/json' -d '{"passcode":"<DEMO_PASSCODE>"}'
```

```bash
curl -b cookies.txt -X POST https://<your-domain>/api/chat -H 'content-type: application/json' -d '{"prompt":"What are the cyber incident reporting requirements for NSW agencies?","conversation_id":"6f1c2b9e-3a4d-4e5f-8a7b-9c0d1e2f3a4b"}'
```

Then check:
- `https://<your-domain>/` returns the app with a `Content-Security-Policy` header.
- Repository paths such as `/CLAUDE.md` return 404.
- The first question after a quiet spell takes about 5–10 s while the PII model loads.

Preview deployments are protected by Vercel Authentication. `vercel curl /api/health --deployment <preview-url>` reaches them from the CLI.

## 6. Updating the documents

```bash
python backend/core/ingestion.py
```

```bash
python scripts/export_index.py
```

Commit `backend/index/` and push. At startup the backend checks the index hashes and the embedding model against the manifest, and refuses to run on a mismatch.

## 7. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Questions time out or return the usage-limit message | Gemini free-tier rate limit. Per-stage timings appear in the function logs (lines starting `⏱ pipeline`). Consider `GROQ_API_KEY`. |
| Every question fails and the logs show `API_KEY_INVALID` | Replace `GOOGLE_API_KEY` and redeploy |
| `/api/auth` returns 500 in production | `SESSION_SECRET` or `DEMO_PASSCODE` is missing, or the secret is shorter than 32 characters |
| Build fails: "function exceeds the maximum size" | A new runtime dependency pushed the bundle over 500 MB. Keep tooling in `requirements-dev.txt`. |

## API reference

| Route | Auth | Purpose |
|---|---|---|
| `GET /api/health` | — | Liveness check; doesn't load the RAG pipeline |
| `POST /api/auth` | — | `{passcode}` → session cookie (HttpOnly, Secure, SameSite=Strict) and token. Wrong passcodes: 5 per 15 minutes per IP |
| `GET /api/session` | Session | Whether the session cookie is still valid |
| `POST /api/logout` | — | Clears the cookie |
| `POST /api/chat` | Session | `{prompt ≤ 1000 chars, conversation_id (UUID)}` → `{answer, citations, metadata}` |
| `POST /api/chat/stream` | Session | Same input; server-sent events `citations`, `token`, `meta`, `done`, `error` |
| `GET /api/chat/greeting` | — | Static greeting |

An optional `X-Gemini-API-Key` header uses the caller's own key for that request. `/api/docs` is available outside production only.
