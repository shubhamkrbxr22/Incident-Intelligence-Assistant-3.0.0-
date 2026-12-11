# Incident Intelligence & Resolution Assistant V3

**One incident in. An evidence-backed decision, cited historical fixes, and an auditable analyst workflow out.**

A secure, single-organization IT service desk decision-support application that classifies incidents, detects duplicate tickets, retrieves relevant historical cases using hybrid search, and recommends verified historical resolutions. When evidence is insufficient, the assistant asks for clarification or escalates to a human analyst instead of guessing. No production fixes are executed automatically.

> **Portfolio project maintained by [Shubham Kumar](https://github.com/shubhamkrbxr22).** The dataset is synthetic. Semantic retrieval is the primary deployment configuration; an offline TF-IDF mode is available. An external LLM is optional and used only for classification, not fix generation.

---

## Contents

[Problem and solution](#problem-and-solution) · [Demo](#demo) · [Architecture](#architecture) · [Requirements coverage](#requirements-coverage) · [Tech stack](#tech-stack) · [Dataset](#dataset) · [Setup and run](#setup-and-run) · [Authentication](#authentication) · [API](#api) · [Evaluation](#evaluation) · [Worked examples](#worked-examples) · [Design decisions](#design-decisions-and-trade-offs) · [Responsible AI](#security-and-responsible-ai) · [Limitations](#assumptions-and-known-limitations) · [Future work](#future-work) · [Project structure](#project-structure) · [Maintainer](#maintainer)

---

## Problem and solution

**Problem.** IT service desks repeatedly diagnose incidents that have already been solved. Inconsistent classification delays routing, duplicate investigations waste analyst time, and relevant resolutions remain buried in historical tickets. A generic chatbot may hallucinate a plausible fix, expose sensitive data, or recommend unsafe actions without adequate evidence.

**Solution.** An evidence-first retrieval and decision pipeline combined with an authenticated analyst workspace:

1. **Authenticate** users and enforce role-based permissions, request quotas, and input validation.
2. **Mask** personal information and credentials; exclude restricted historical tickets from retrieval.
3. **Retrieve** up to 20 historical cases through BM25 keyword matching and semantic vector similarity (or TF-IDF in lightweight mode).
4. **Fuse** rankings with query-aware weighted Reciprocal Rank Fusion (RRF), favoring keywords for explicit error codes.
5. **Rerank** candidates using relevance, term overlap, error-code consistency and optionally a local Cross-Encoder; retain the top five.
6. **Classify** category, subcategory and assignment group using weighted neighbour voting, with optional validated LLM triage. Calculate priority from business impact and urgency.
7. **Gate** recommendations using absolute evidence checks, competing causes, vagueness and critical-incident rules.
8. **Recommend** up to three historical resolution paths with verbatim citations, or request clarification/human review.
9. **Record** the analysis, analyst feedback, actor identity, lifecycle timestamps and performance metrics in PostgreSQL (SQLite in manual fallback mode).

## Demo

The React application provides login, incident submission, similarity results, evidence-backed resolution paths, history, analyst feedback, performance metrics and admin account management.

After completing [Setup and run](#setup-and-run), visit **http://localhost:3000** and sign in with the admin account you created. Submit a ticket with a title, description, impact and urgency. Inspect similar historical incidents and the decision reason. Record feedback and, when the incident has actually been resolved, record its resolution separately.

Unlike the legacy Streamlit sample mode, the supported V3 React frontend submits requests to the live FastAPI pipeline. No external LLM key is necessary in either local TF-IDF or local neural semantic retrieval mode.

---

## Architecture

### System architecture

```mermaid
flowchart TD
    U["Admin / Analyst / Viewer"] --> UI["React + Vite<br/>Login, Analysis, History, Metrics, Users"]
    UI --> PX["Same-origin proxy<br/>Nginx in Docker / Vite in development"]
    PX --> API["FastAPI + Pydantic<br/>REST endpoints"]
    API --> SEC["JWT session + RBAC<br/>CSRF, body limits, rate limiting"]
    SEC --> ENG["Incident decision engine<br/>src/v2/engine.py"]
    SEC --> AUTH["Argon2id password authentication<br/>Optional Google OIDC"]
    AUTH -. "Authorization code + PKCE" .-> GOOGLE["Google identity provider"]
    ENG --> RET["Hybrid retrieval<br/>BM25 + MiniLM / TF-IDF"]
    RET --> KB[("CSV historical ticket corpus")]
    RET --> PGV[("Optional pgvector<br/>exact cosine search")]
    RET --> ENG
    ENG --> STORE["Audit, feedback and metrics<br/>src/v2/storage.py"]
    AUTH --> DB[("PostgreSQL / SQLite<br/>Users, sessions, quotas, analyses, events")]
    SEC --> DB
    STORE --> DB
```

### Incident analysis pipeline

```mermaid
flowchart TD
    T["New ticket<br/>title, description, filters, impact, urgency"] --> M["1. PII / credential masking"]
    KB[("1,000 synthetic tickets<br/>900 searchable, 100 restricted excluded")] --> BM
    KB --> V
    M --> BM["2a. BM25<br/>Exact keyword retrieval"]
    M --> V["2b. Vector retrieval<br/>MiniLM semantic or TF-IDF fallback"]
    M --> W["Query-aware fusion weights<br/>Error code detection"]
    BM --> F["3. Weighted RRF<br/>Top 20 candidates, k = 60"]
    V --> F
    W --> F
    F --> R["4. Rerank<br/>Similarity, term overlap, code match<br/>Optional Cross-Encoder; keep top 5"]
    FB["Query-specific analyst feedback"] -. "Ranking adjustment" .-> R
    R --> C["5. Classification<br/>Weighted neighbour vote + priority matrix"]
    C --> G{"6. Evidence gate<br/>Resolved evidence, support, consistency, safety"}
    R --> G
    G -->|"One qualified cause"| A["answered"]
    G -->|"Competing qualified causes"| MP["multiple_paths"]
    G -->|"Too vague"| NC["needs_clarification"]
    G -->|"Weak evidence / P1 / suspicious input"| HR["needs_human_review"]
    A --> REC["7. Extract historical resolution<br/>Verbatim step with source ticket"]
    MP --> REC
    C --> LLM["Optional LLM triage<br/>Validated label triple only"]
    LLM --> OUT
    REC --> OUT["8. Analysis result<br/>Labels, evidence, decision, telemetry"]
    NC --> OUT
    HR --> OUT
    OUT --> DB[("9. Audit store")]
    DB --> REVIEW["Analyst review, feedback<br/>Record actual resolution"]
    REVIEW -. "Future matching query" .-> FB
    DB --> MET["Latency, outcome, decision and resolution metrics"]
```

`Engine.analyze()` in [src/v2/engine.py](src/v2/engine.py) orchestrates the flow. The optional LLM can refine category, subcategory and assignment group **after** the deterministic gate is evaluated; it cannot change priority, gate decisions or resolution content.

### Adaptive hybrid retrieval

BM25 catches product names and error codes; MiniLM captures related meanings even when wording differs. The local fallback combines word-level and character-level TF-IDF similarities. The candidate rankings are merged using:

$$RRF(d) = \frac{w_b}{60+r_b(d)} + \frac{w_v}{60+r_v(d)}$$

| Query type | BM25 weight | Vector weight |
|---|---:|---:|
| Explicit error code detected | 0.80 | 0.20 |
| Other queries | 0.35 | 0.65 |

These are heuristic initial weights, not demonstrated optimal settings. The deterministic support score combines vector similarity (52%), query-term overlap (28%) and lexical similarity (20%), with error-code bonuses/conflict penalties and optional Cross-Encoder scoring. Feedback adjusts ranking for the same normalized masked query, not the underlying evidence threshold. Support scores are not calibrated probabilities.

### Priority policy

| Impact / Urgency | High | Medium | Low |
|---|---|---|---|
| High | P1 | P2 | P3 |
| Medium | P2 | P3 | P4 |
| Low | P3 | P4 | P4 |

Missing impact or urgency produces no policy-derived priority. P1 always requires immediate human triage. The matrix is an example organizational policy, not a universal ITSM standard.

---

## Requirements coverage

| ID | Requirement | Implementation |
|---|---|---|
| FR-01 | Category, subcategory, assignment group and priority | `classify()`, `priority()` in [engine.py](src/v2/engine.py); optional [llm_triage.py](src/v2/llm_triage.py) |
| FR-02 | Similar tickets and open duplicate detection | `Retrieval.search()`, `rerank()` in [retrieval.py](src/v2/retrieval.py); `Engine.analyze()` |
| FR-03/04 | Resolution paths with source evidence | `recommend()` in [engine.py](src/v2/engine.py), extractive steps with source IDs and verbatim quotes |
| FR-05 | Clarification or human escalation | `gate()` in [engine.py](src/v2/engine.py) |
| FR-06 | Analyst feedback | `Store.feedback()`, `adjustments()` in [storage.py](src/v2/storage.py); React controls |
| FR-07 | Metadata and date filters | `allowed()` in [retrieval.py](src/v2/retrieval.py), API validation |
| FR-08 | Audit trail and analysis history | `Store.save()`, `get()`, `events()`, `history()` in [storage.py](src/v2/storage.py) |
| FR-09 | Timing and MTTR reporting | `Store.metrics()`, `resolve()`; separates historical MTTR and live decision/resolution intervals |
| V3-01 | Authentication and access control | [auth.py](src/api/auth.py): JWT, Argon2id, optional Google OIDC, RBAC |
| V3-02 | Request abuse protection | [limits.py](src/api/limits.py), API middleware: shared quotas, CSRF and request size checks |

---

## Tech stack

| Technology | Why it is used |
|---|---|
| Python 3.12 | Data processing, retrieval and API implementation; recommended runtime |
| React + Vite | Interactive analyst workflow with reusable frontend components |
| FastAPI + Uvicorn | Typed REST interface, middleware and interactive OpenAPI docs |
| Pydantic | Validate input fields and optional LLM output |
| NumPy | Efficient numerical similarity and ranking operations |
| scikit-learn TF-IDF | Lightweight word/character n-gram fallback and lexical reranking signal |
| Custom BM25 | Exact technical keyword matching, with explicit scoring implementation |
| Sentence Transformers MiniLM | Local semantic embeddings; no per-request external embedding API |
| Cross-Encoder (optional) | Joint query/document relevance scoring for shortlisted candidates |
| PostgreSQL + psycopg | Shared persistent storage and atomic database operations across workers |
| pgvector (optional) | Store and query dense vectors using exact cosine search alongside relational data |
| SQLite | Zero-server fallback for development and automated tests |
| PyJWT | Signed session authentication with expiration and server-side revocation |
| Argon2id | Memory-hard password hashing |
| Google OAuth 2.0 / OpenID Connect | Optional verified Google identity login for invited users |
| OpenAI API (optional) | Structured classification only; no generated fixes |
| Docker Compose + Nginx | Reproducible multi-service deployment and same-origin reverse proxy |
| pytest + GitHub Actions | Automated backend verification and frontend build CI configuration |

## Dataset

[data/tickets_all.csv](data/tickets_all.csv) contains **1,000 synthetic incidents**, not customer or production records.

| Property | Value |
|---|---|
| Ticket identifiers | INC00001–INC01000 |
| Categories | Access, Application, Configuration, Hardware, Network (200 each) |
| Priority distribution | P1: 100; P2: 250; P3: 400; P4: 250 |
| Status | 850 resolved; 150 open |
| Restricted tickets | 100, excluded from indexing |
| Searchable tickets | 900: 762 resolved and 138 open |
| Ground truth | `issue_group` identifies related historical cases; excluded from public retrieval records |
| Sensitive-data examples | Synthetic emails, phone numbers and employee IDs used to test masking |

The 16 columns are `ticket_id`, `title`, `description`, `category`, `subcategory`, `priority`, `application`, `environment`, `assignment_group`, `status`, `root_cause`, `resolution`, `created_at`, `resolved_at`, `issue_group`, `is_restricted`.

Open tickets can be flagged as duplicates but cannot support a fix. Only eligible resolved cases with populated root cause and resolution pass the evidence gate. The source corpus remains CSV; PostgreSQL persists application records and optionally the vector index.

---

## Setup and run

### Option A — Docker Desktop (recommended for PostgreSQL + semantic retrieval)

Install Docker Desktop with Compose, start it, then open PowerShell in the project root.

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
notepad .env
```

Set `JWT_SECRET` to the generated value and `POSTGRES_PASSWORD` to a strong random hexadecimal password. Retain the default semantic settings below:

```dotenv
APP_ORIGIN=http://localhost:3000
COOKIE_SECURE=0
VECTOR_MODE=semantic
CROSS_ENCODER=1
PGVECTOR_SEARCH=1
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
LLM_TRIAGE=0
```

Never commit `.env`. `COOKIE_SECURE=0` is for localhost HTTP only.

```powershell
docker compose up --build -d
docker compose logs -f api
```

Once the API starts, press Ctrl+C to stop watching logs (the services continue running). Create an initial admin:

```powershell
docker compose exec api python -m scripts.create_admin --email admin@example.com
```

Enter your own password. The terminal hides password characters. Open **http://localhost:3000** and sign in. First model initialization and indexing occur on analysis and require internet if the models are not cached. Only the frontend port is published in Compose.

Stop services with `docker compose down`. Named database/model volumes persist; `down -v` deletes them.

For a lightweight PostgreSQL smoke test, set `INSTALL_SEMANTIC=0`, `VECTOR_MODE=local`, `CROSS_ENCODER=0`, `PGVECTOR_SEARCH=0` before building.

### Option B — Manual Windows development (SQLite fallback)

Requires Python 3.12 and Node.js 22 (recommended). Run in the project root, not inside `frontend`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
notepad .env
```

If `.env` already exists, edit it instead of overwriting your credentials. Set your generated `JWT_SECRET` and use:

```dotenv
APP_ORIGIN=http://localhost:3000
COOKIE_SECURE=0
VECTOR_MODE=local
CROSS_ENCODER=0
PGVECTOR_SEARCH=0
LLM_TRIAGE=0
```

Leave `DATABASE_URL` unset for SQLite. In terminal 1, create the admin once and run the backend:

```powershell
python -m scripts.create_admin --email admin@example.com
python -m uvicorn src.api.main:app --port 8000
```

In terminal 2 (starting from project root):

```powershell
cd frontend
npm install
npm run dev -- --port 3000 --strictPort
```

Open `http://localhost:3000` for React and `http://localhost:8000/docs` for Swagger. Keep both terminals running. On macOS/Linux, use `python3 -m venv .venv`, `source .venv/bin/activate` and `cp .env.example .env`.

### Enable semantic retrieval in manual mode

```powershell
python -m pip install -r requirements-semantic.txt
```

Set `VECTOR_MODE=semantic`, `CROSS_ENCODER=1`; keep `PGVECTOR_SEARCH=0` unless a configured PostgreSQL database with the vector extension is available. Restart the backend. Local neural inference does not need an OpenAI key.

### Optional LLM classification

```powershell
python -m pip install -r requirements-llm.txt
```

```dotenv
LLM_TRIAGE=1
OPENAI_API_KEY=your_key
LLM_MODEL=gpt-4o-mini
```

Restart the backend. The LLM selects a valid label triple from retrieved candidates; invalid output or API failure retains local classification. Fixes remain extractive. If using Docker, ensure the OpenAI dependency is installed in the API image before enabling this mode.

### Common setup issues

| Issue | Fix |
|---|---|
| `pytest` not recognized | Activate `.venv`, install requirements, run `python -m pytest -v` |
| `No module named src.api` | Run Uvicorn from the project root |
| Port 8000 already used | Stop the old backend or verify the correct backend is already running |
| Vite switches to port 3001 | Stop the old frontend and restart on port 3000 with `--strictPort` |
| CSRF validation failed | Use exactly `http://localhost:3000`, match `APP_ORIGIN`, restart backend after changes |
| Password typing invisible | Expected behavior of hidden terminal password input; type and press Enter |

---

## Authentication

### Local credentials and roles

| Role | Permissions |
|---|---|
| Admin | Analyze, read history/metrics, record feedback and resolution, manage accounts |
| Analyst | Analyze, read history/metrics, record feedback and resolution |
| Viewer | Read-only access to shared workspace records |

Passwords are hashed using Argon2id. Login issues a signed HS256 JWT with a one-hour expiry in an HttpOnly SameSite=Lax cookie. The server tracks session IDs, allowing logout and account changes to revoke access. Tokens are not stored in browser localStorage.

### Google OAuth / OpenID Connect

Create a Web application OAuth client in Google Cloud Console. Configure consent and test users as needed, and register exactly:

```text
http://localhost:3000/api/auth/google/callback
```

Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` in `.env`. Restart the manual backend or recreate the Docker API:

```powershell
docker compose up -d --force-recreate api
```

An admin must invite a Google-only user (leave password blank). Existing password accounts are not automatically linked. The flow uses authorization code, PKCE, state, nonce, and ID token signature/issuer/audience/expiry validation. Initial linking requires verified Gmail or Workspace identity. Google tokens are not retained. Production requires HTTPS, a registered HTTPS callback, matching origin and `COOKIE_SECURE=1`.

---

## API

Paths below are direct FastAPI routes. The React client accesses them through the `/api` proxy prefix.

| Method | Path | Access / purpose |
|---|---|---|
| GET | `/health` | Public service status |
| GET | `/auth/config` | Public Google login availability |
| POST | `/auth/login` | Password authentication |
| GET | `/auth/me` | Current authenticated user |
| POST | `/auth/logout` | Revoke session |
| GET | `/auth/google/start` | Initiate Google login |
| GET | `/auth/google/callback` | Complete Google OIDC |
| GET / POST | `/auth/users` | Admin: list / invite users |
| PATCH | `/auth/users/{uid}` | Admin: change account settings |
| GET | `/taxonomy` | Authenticated: allowed filter values |
| POST | `/analyze` | Analyst/admin: analyze ticket |
| GET | `/analyses` | Authenticated: paginated history |
| GET | `/analyses/{id}` | Authenticated: full analysis |
| POST | `/analyses/{id}/feedback` | Analyst/admin: feedback |
| POST | `/analyses/{id}/resolve` | Analyst/admin: record actual resolution |
| GET | `/analyses/{id}/events` | Authenticated: audit trail |
| GET | `/metrics` | Authenticated: timing and outcome metrics |

Example analysis request (authenticated session and `X-CSRF: 1` required):

```json
{
  "title": "Account locks after VPN reconnect",
  "description": "After changing my password yesterday, VPN auto-reconnect locks my domain account. Only my account is affected.",
  "impact": "low",
  "urgency": "high",
  "filters": {}
}
```

The response contains the masked ticket, classification, similar tickets, decision reason, outcome, recommendation, open duplicates, timestamps, telemetry and analysis ID. The example is a request, not a claim about the actual recommendation returned.

---

## Evaluation

### Automated testing

```powershell
python -m pytest -v
```

**34 tests passed** in the delivered backend suite; the maintainer also reproduced 34 passing tests on Windows with Python 3.12.4 (21.29 seconds, 3 deprecation warnings). Tests cover masking, access control, revocation, CSRF, request limits, shared quotas, Google invitation rules, priority, retrieval weights, grounding, abstention, restricted tickets and optional LLM validation. The Google invitation tests do not prove a live Google callback works.

### Retrieval and decision benchmark

The retained V2 benchmark uses chronological holdout at 2026-10-01, with 603 historical resolved cases and 187 known future cases. It excludes future evidence and uses `issue_group` only as an evaluation label. The 20 negative challenges are separate; the future-known sample had no naturally unseen issue groups.

Reproduce or extend the benchmark:

```powershell
python -m scripts.evaluate --mode local --output docs/evaluation_local.json
python -m scripts.evaluate --mode semantic --output docs/evaluation_semantic.json
```

Use the local configuration without pgvector or Cross-Encoder for the lightweight baseline. Install neural dependencies before semantic evaluation. Results below are retained from [docs/evaluation_v2.json](docs/evaluation_v2.json), not a new V3 neural evaluation.

| Method (local mode) | Hit Rate@5 | Recall@5 | MRR@5 |
|---|---:|---:|---:|
| BM25 | 74.87% | 48.26% | 0.5867 |
| TF-IDF vectors | 75.94% | 52.32% | 0.6012 |
| Static hybrid | 75.94% | 50.18% | 0.6099 |
| Adaptive hybrid | 75.40% | 49.78% | 0.6094 |
| Adaptive + deterministic rerank | 77.01% | 52.41% | 0.6160 |

Hit Rate@5 measures whether at least one relevant result appears; Recall@5 measures the fraction of all relevant documents retrieved; MRR rewards a high rank for the first relevant result.

| Decision metric | Retained result |
|---|---:|
| No-evidence challenges withheld | 20/20 |
| Known cases receiving recommendations | 9/187 (4.81%) |
| Recommended cases with all paths in correct issue group | 6/9 |
| Invalid verbatim step quotes | 0 |
| Category accuracy / macro F1 | 80.75% / 0.6816 |
| Subcategory accuracy / macro F1 | 74.87% / 0.7135 |
| Assignment group accuracy / macro F1 | 68.98% / 0.5907 |
| Mean / P95 local benchmark latency | 2.84 ms / 4.59 ms |

The latency figures are local benchmark measurements, not end-to-end production or neural inference latency. The gate is too conservative: safe abstention on the negative challenge set comes with low known-case recommendation coverage. Zero invalid quotes does not prove that a historical resolution is applicable to a new incident. The adaptive method does not independently outperform every baseline, so the weights require further validation.

### Timing and MTTR

The metrics endpoint distinguishes historical synthetic creation-to-resolution time, live analysis latency, submission-to-analyst-decision time and submission-to-reported-resolution time. These have different start points and populations. An analyst decision is not equivalent to a resolved incident. **No measured causal reduction in actual MTTR is claimed.**

---

## Worked examples

### 1. Sensitive data masking

```text
Before: Contact neha.j@example.com or +91-90000-00011, employee ID EMP-0192.
After:  Personal identifiers replaced by masking placeholders.
```

Ticket identifiers, dates and technical error codes are preserved by the tested masking rules.

### 2. Open duplicate and critical incident (observed local UI example)

Input: `locked out vpn drop`

The observed UI analysis returned Access / Account locked, P1 (selected impact/urgency inputs were not provided in the captured output), `needs_human_review`, and open duplicate `INC00006`. Resolved candidates `INC00024` and `INC00051` described stale saved VPN credentials after reconnecting. The P1 rule withheld a recommendation. The retrieved historical evidence is not proof that the same cause applies here.

### 3. Decision behavior

| Scenario | Expected policy outcome |
|---|---|
| Sufficient qualified evidence, one historical cause | `answered` |
| Multiple qualified competing causes | `multiple_paths` |
| Insufficient diagnostic detail | `needs_clarification` |
| Unknown error code, weak evidence, critical priority or suspicious instructions | `needs_human_review` |
| Only open matching tickets | `needs_human_review` if no other resolved evidence qualifies |

These are intended policy outcomes, not a guarantee for every paraphrase. The automated suite covers vague, novel, unknown-code, critical and suspicious-input cases.

---

## Design decisions and trade-offs

| Decision | Instead of | Rationale / trade-off |
|---|---|---|
| BM25 + semantic vectors | Vector-only search | Preserve exact error codes and semantic paraphrases; requires two scoring paths |
| Adaptive weighted RRF | Fixed weights or raw-score addition | Rank fusion avoids mixing incompatible raw score scales; query weights need independent tuning |
| Local MiniLM | Hosted embedding API | No per-query external API dependency; requires model downloads and compute |
| Optional Cross-Encoder | LLM reranking of all tickets | Joint relevance scoring for a small shortlist; adds latency and does not prove root cause |
| TF-IDF fallback | Making neural dependencies mandatory | Easier offline testing and lightweight startup; weaker semantic capability |
| Weighted neighbour classification | LLM-only classification | Explainable, cheap and available without API; depends on retrieved evidence |
| Impact-urgency matrix | LLM or text-only priority | Consistent policy, but requires accurate business-impact inputs |
| Deterministic gate | LLM self-reported confidence | Traceable acceptance rules; conservative thresholds reduce coverage |
| Extractive resolution | Unconstrained generated fixes | Verbatim historical evidence limits invented steps; less customized synthesis |
| PostgreSQL + pgvector | SQLite-only or separate vector service | Shared relational records and optional vector search in one DB; operational overhead |
| Exact vector search | HNSW / ANN | Simple and exact for 900 searchable records; requires benchmarking at scale |
| React | Streamlit prototype | Dedicated authenticated workflow; additional frontend build and maintenance |
| JWT + revocable sessions | Stateless JWT only | Logout and access changes invalidate sessions; database lookup adds overhead |
| Database-backed quotas | Per-process counters | Shared limits across workers; fixed windows allow bursts around boundaries |
| Query-specific feedback | Global popularity boosts | Reduces unrelated feedback effects; exact-query matching limits generalization |
| Plain Python pipeline | Mandatory LangChain/LangGraph | Explicit control over scoring, gates and tests; custom orchestration requires maintenance |

---

## Security and responsible AI

- **Authentication:** Argon2id, signed expiring cookies, server-side session revocation, optional invite-only Google OIDC.
- **Authorization:** backend role checks, not only hidden frontend buttons. One shared organizational workspace, not tenant isolation.
- **CSRF:** state-changing requests require `X-CSRF: 1`; a supplied Origin must match the configured origin. Same-origin proxy architecture.
- **Data protection:** mask recognized PII and credential patterns; exclude restricted tickets before indexing; do not expose `issue_group` as retrieval evidence.
- **Grounding:** only eligible resolved tickets support resolution paths; steps are extracted verbatim with source IDs. Historical evidence still needs applicability review.
- **Safety:** explicit gate for weak/vague/critical/suspicious cases; no automatic execution or ITSM changes. Pattern-based injection screening is not comprehensive protection.
- **Auditability:** actor IDs, masked inputs, candidates, decisions, feedback and reported resolution events persist. Audit logs are not claimed to be tamper-proof.
- **Secrets:** keep `.env`, database files and caches out of Git; production requires managed secrets, HTTPS and restricted proxy trust.

### Rate limiting and request controls

| Operation | Default limit |
|---|---:|
| Login attempts per IP | 10/min |
| Login attempts per account | 5/min |
| Google OIDC requests per IP | 20/min |
| Ticket analyses per authenticated user | 20/min |
| Feedback/resolution writes per user | 60/min |
| State-changing request body | 32 KiB |

The fixed-window limiter uses shared database counters, including atomic UPSERT in PostgreSQL. Excess requests return HTTP 429 and `Retry-After`; oversized bodies return HTTP 413. Configure limits in `.env`. Production needs additional edge-level abuse protection and monitoring.

---

## Assumptions and known limitations

- The dataset is synthetic, small and grouped into related cases. Results do not establish real-world effectiveness.
- Known-case recommendation coverage is only 9/187 in the retained local benchmark. Evidence threshold calibration and independent testing are necessary.
- Local TF-IDF is not neural semantic search. The default Docker semantic configuration has not been benchmarked end to end in the delivered evaluation.
- PostgreSQL/pgvector, Docker and live Google OAuth were not end-to-end verified in the delivery environment. The React build was not executed there due to npm registry access; subsequent local UI use was observed, not a complete frontend integration test.
- Optional LLM triage does not generate resolutions. The current default system is an evidence-first retrieval-based AI assistant, not a fully generative resolution agent.
- Exact historical citations verify provenance but do not establish causal correctness. Pattern-based masking and prompt-injection checks are not comprehensive security guarantees.
- The corpus remains a CSV file, and the vector index is exact search rather than HNSW. There is no live ITSM integration, multi-tenant isolation or measured load capacity.
- Feedback is restricted to exact normalized masked query matches, not model retraining.
- No production readiness, real MTTR reduction, or new neural accuracy claim is made.

## Future work

- Tune the evidence gate using a separate validation set; report safety/coverage curves on unseen issue groups.
- Benchmark semantic retrieval and Cross-Encoder against lexical baselines, including error-code and paraphrase slices.
- Add evidence-grounded LLM resolution synthesis with step-level support checks and an extractive fallback.
- Test PostgreSQL concurrency, live Google OIDC, Docker deployments and React integration; replace deprecated FastAPI startup events with lifespan handling.
- Expand realistic data, evaluate PII leakage and adversarial inputs, and add independent analyst review.
- Integrate live ITSM ingestion, separate actual diagnosis and resolution intervals, and evaluate time savings in a controlled pilot.
- Add connection pooling, schema migrations, monitoring, backups and optional Redis distributed caching; benchmark approximate vector indexes only when scale warrants them.

---

## Project structure

```text
Incident_Intelligence_Assistant_v3/
├── data/
│   └── tickets_all.csv          # Synthetic historical knowledge base
├── docs/
│   ├── INTERVIEW.md             # V2 interview notes
│   ├── INTERVIEW_V3.md          # V3 architecture and trade-offs
│   ├── evaluation_v1_original.md
│   └── evaluation_v2.json      # Retained chronological benchmark
├── frontend/
│   ├── src/
│   │   ├── main.jsx            # React application
│   │   └── style.css           # UI styling
│   ├── package.json
│   ├── vite.config.js          # Development API proxy
│   ├── nginx.conf              # Deployment reverse proxy
│   └── Dockerfile
├── scripts/
│   ├── create_admin.py         # Initial admin creation
│   └── evaluate.py             # Retrieval and decision benchmark
├── src/
│   ├── data.py                 # Load, filter and taxonomy
│   ├── masking.py              # Sensitive text masking
│   ├── api/
│   │   ├── main.py             # REST API and middleware
│   │   ├── auth.py             # JWT, RBAC and Google OIDC
│   │   └── limits.py           # Shared request quotas
│   └── v2/
│       ├── engine.py           # Classification, gate, extractive fixes
│       ├── retrieval.py        # BM25, vectors, RRF, reranking
│       ├── llm_triage.py       # Optional validated LLM classification
│       ├── storage.py          # Audit, feedback, lifecycle and metrics
│       └── vector_db.py        # Optional pgvector search
├── tests/
│   ├── test_masking.py
│   ├── test_security.py
│   └── test_v2.py
├── legacy/                     # Historical V1 implementation
├── ui/                         # Legacy Streamlit interface
├── .github/workflows/ci.yml     # CI configuration
├── .env.example
├── .gitignore
├── compose.yaml
├── Dockerfile
├── requirements.txt
├── requirements-semantic.txt
├── requirements-llm.txt
├── pytest.ini
└── README.md
```

## Maintainer

**Shubham Kumar** — Project maintainer

GitHub: [shubhamkrbxr22](https://github.com/shubhamkrbxr22)
