# Incident Intelligence & Resolution Assistant V3

A secure, single-organization IT service desk decision-support application. React + FastAPI + PostgreSQL/pgvector, with BM25, MiniLM semantic retrieval, adaptive reciprocal rank fusion, optional cross-encoder and evidence-first resolution. It recommends historical fixes for human review, never executes them.

## Run on Windows (Docker Desktop, recommended)

Install Docker Desktop with Compose, start it, and open PowerShell in this folder.

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Open `.env` and replace `JWT_SECRET` with the generated secret. Set `POSTGRES_PASSWORD` to a strong random hexadecimal password (avoids URL escaping issues). Keep `COOKIE_SECURE=0` only for localhost. Semantic mode is configured by default; the first build and analysis download models and need internet access.

```powershell
docker compose up --build -d
docker compose logs -f api
```

After the API starts, press Ctrl+C to exit log viewing (services keep running). Create your initial admin (choose your own email and password):

```powershell
docker compose exec api python -m scripts.create_admin --email admin@example.com
```

Visit http://localhost:3000 and sign in. In **Users**, invite analyst or viewer accounts. API is intentionally not exposed externally in Compose; for direct Swagger testing use the manual development mode below. Stop using `docker compose down`. The database and model cache persist in named volumes. Do not use `down -v` unless you intend to erase them.

For a lightweight smoke test without neural downloads, set `INSTALL_SEMANTIC=0`, `VECTOR_MODE=local`, `CROSS_ENCODER=0`, `PGVECTOR_SEARCH=0` in `.env` before building. PostgreSQL remains the database; this fallback uses TF-IDF, **not semantic embeddings**.

## Google OAuth / OpenID Connect

Create a Web application OAuth client in Google Cloud Console, configure the consent screen and test users as applicable, and register the exact redirect URI `http://localhost:3000/api/auth/google/callback`. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI` in `.env`; recreate API with `docker compose up -d --force-recreate api`. An administrator must create an invited Google-only account (leave password blank). Google login is then available on the sign-in screen. Existing password accounts are intentionally not auto-linked. Initial Google linking requires verified Gmail or Workspace identity. Uses authorization code + PKCE, state, nonce, signature/issuer/audience/expiry validation. Google tokens are not retained. For production use HTTPS, registered HTTPS callback, `APP_ORIGIN` and `COOKIE_SECURE=1`.

## Manual local development (SQLite fallback)

Python 3.12 and Node 22 recommended. Copy `.env.example`, set a random JWT secret, `VECTOR_MODE=local`, `CROSS_ENCODER=0`, `PGVECTOR_SEARCH=0`. Do not set `DATABASE_URL` for this fallback. In PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m scripts.create_admin --email admin@example.com
python -m uvicorn src.api.main:app --port 8000
```

Second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. Vite proxies `/api` to FastAPI. Direct API docs: http://localhost:8000/docs. For neural retrieval install `requirements-semantic.txt`, set `VECTOR_MODE=semantic`, `CROSS_ENCODER=1`. PostgreSQL use `DATABASE_URL=postgresql://...` and optionally `PGVECTOR_SEARCH=1` with semantic mode and vector extension. Optional LLM classification requires `requirements-llm.txt`, `LLM_TRIAGE=1` and `OPENAI_API_KEY`. Generation of fixes remains extractive. Legacy Streamlit UI is retained for historical reference, not the supported V3 frontend.

## Architecture

React -> FastAPI -> JWT session / RBAC / CSRF / request quotas -> PII masking -> BM25 + dense MiniLM vectors (or TF-IDF fallback) -> adaptive weighted RRF -> support rerank / optional cross-encoder -> evidence gate -> historical cited fixes, clarification or escalation -> analyst review and audit. PostgreSQL stores accounts, sessions, rate counters, analyses, feedback, events and optional vector index. The initial ticket corpus remains CSV; pgvector uses exact cosine search, not HNSW. Semantic model initialization and index creation occur on first analysis.

### Security and rate limiting

- Passwords hashed using Argon2id; signed HS256 JWT session expires after one hour, delivered in an HttpOnly SameSite=Lax cookie, not localStorage. Server stores revocable session IDs. Role updates and disablement invalidate sessions.
- Admin manages accounts; analyst analyzes and records feedback/resolution; viewer reads only. This is one shared workspace, not tenant isolation.
- State-changing requests require `X-CSRF: 1`; mismatched Origin is rejected. Same-origin frontend/proxy; no permissive CORS.
- Fixed-window quotas stored in PostgreSQL with atomic UPSERT, shared across workers. Defaults: login 10/IP/min and 5/account/min; OAuth 20/IP/min; analysis 20/user/min; feedback/resolution 60/user/min. Exceeding returns HTTP 429 and Retry-After. Request bodies limited to 32 KiB. Limits configurable in `.env`.
- The Nginx reverse proxy overwrites forwarded IP and only frontend is exposed; trust forwarded headers only from a controlled proxy. Fixed windows allow boundary bursts. Production needs TLS, managed secrets, connection pooling, edge-level protection, backups, monitoring and security review.

## Test

```powershell
python -m pytest -q
python -m scripts.evaluate --mode local --output docs/evaluation_local.json
```

Run tests without live `.env` semantic/pgvector configuration (or set `VECTOR_MODE=local`, `PGVECTOR_SEARCH=0`, `CROSS_ENCODER=0` in environment). The delivered backend suite passed 34 tests using SQLite/local retrieval. PostgreSQL/pgvector, real Google OAuth callback, Docker, semantic mode and React build were not executed here. npm registry was unavailable. CI configuration builds the frontend when network access is available. No new accuracy or actual MTTR-reduction claim is made. V2 benchmark retained in `docs/evaluation_v2.json`: local retrieval Hit Rate@5 77.01%; 20/20 no-evidence escalations but only 9/187 known cases received recommendations (6 matched correct issue group). Neural evaluation and gate tuning remain essential before deployment.

## Interview preparation

See `docs/INTERVIEW_V3.md` for architecture decisions and honest limits. `docs/INTERVIEW.md` is V2 historical documentation. Original 1,000-ticket dataset is synthetic and legacy evaluation is not real-world validation.
