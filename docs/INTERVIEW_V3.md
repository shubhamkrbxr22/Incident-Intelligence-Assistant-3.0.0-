# Interview defence — V3

**Problem:** IT support analysts repeatedly diagnose the same incidents and may miss relevant historical fixes. The assistant retrieves comparable cases and returns auditable fixes, or abstains when evidence is inadequate. It does not autonomously resolve production incidents.

| Question | Answer |
|---|---|
| Why React over Streamlit? | React supports a dedicated authenticated workspace, reusable UI and user management independent of the API. Streamlit was adequate for prototype iteration. |
| Why PostgreSQL over SQLite? | Shared concurrent access, transactional writes and centralized auth, audit and rate counters; pgvector supports dense vector retrieval alongside relational metadata. SQLite remains a lightweight test fallback. |
| Why JWT and OAuth? | JWT is the application's signed session token; Google OAuth/OIDC is an external identity verification flow. They solve different problems. JWT sessions are revocable through database-backed IDs. |
| Why HttpOnly cookie? | JavaScript cannot directly read the token, reducing token theft via XSS. Cookie auth needs CSRF protection, implemented via custom header and Origin check. |
| Why Argon2id? | Memory-hard password hashing makes offline guessing more expensive; passwords are not stored as plaintext. |
| Why RBAC? | Viewers cannot run analyses or write feedback; analysts can; admins manage access. Authorization is enforced server-side, not just by UI. |
| Why database-backed rate limiting? | Atomic fixed-window counters are shared across API workers, protect login and AI workload, and return 429 with Retry-After. Redis is a possible high-throughput alternative; boundary bursts remain a limitation. |
| Why BM25 + dense vectors? | BM25 catches exact error codes; MiniLM captures semantic paraphrases; weighted RRF combines ranks without requiring comparable raw scores. Validate against both standalone baselines. |
| Why abstain? | A plausible but unsupported fix may waste analyst time or harm production; evidence sufficiency must be measured separately from retrieval. V2 local coverage is low and needs improvement. |
| Why pgvector exact search? | Small synthetic corpus does not justify ANN complexity. Benchmark HNSW at scale before adopting it. |
| Did you reduce MTTR? | Not established. We track assistant latency, analyst decision time, and analyst-reported resolution separately. A matched controlled real-world study is needed. |

**Verification:** 34 backend tests passed in local SQLite mode. Actual PostgreSQL, Google OAuth, React build, Docker and semantic model execution are not verified here. Never describe untested integrations as validated production deployments. V2 evaluation results are preserved and not presented as V3 semantic results.
