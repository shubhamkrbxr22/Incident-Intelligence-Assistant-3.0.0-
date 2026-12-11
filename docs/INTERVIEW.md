# Interview defense

## Problem and contribution
A service desk repeatedly investigates similar incidents. The tool searches resolved history, proposes prior fixes with exact source text, abstains when support is inadequate, and records analyst decisions. This is decision support, not automated remediation.

## Explain your design
- BM25: exact tokens/error codes. Local vector baseline: word/character TF-IDF cosine, not neural semantic embeddings. Optional MiniLM: dense sentence vectors; useful for paraphrases, requires benchmarking.
- Weighted reciprocal rank fusion: sums weighted reciprocal ranks, avoids comparing incompatible raw BM25/cosine scores. Error-code queries receive more lexical weight. Existing local results do not prove adaptive retrieval is always better.
- Reranking: absolute support combines vector similarity, overlap and lexical similarity; conflicting codes are penalized. Optional cross-encoder jointly scores query and candidate. It is not a root-cause verifier.
- Evidence gate: resolved cases only, minimum support, code consistency, ambiguity handling; critical incidents go to humans. Scores are heuristics, not calibrated probabilities. Grounded quotation does not prove the fix applies.
- Classification: weighted neighbour voting; optional schema-validated LLM may select only a supported label triple. Priority comes from impact and urgency, not guessed from vague text.
- Privacy: restricted rows excluded before indexes are built; regex redacts common identifiers and secrets. Not complete DLP; real enterprise needs ACLs, tenant isolation, security review.
- Feedback: only same normalized query and candidate; bounded boost changes ranking, never evidence score. Not model fine-tuning.
- Database: SQLite for demo, PostgreSQL option for concurrent audit; pgvector supports exact dense retrieval. HNSW not implemented; benchmark at scale before adding it.
- Reliability: fail closed on analysis error, optional LLM timeout and fallback. Rate limiter and cache are local process only; use gateway/distributed infrastructure for production.
- MTTR: historical synthetic ticket creation-to-resolution differs from assistant analysis and analyst decision time. Do not claim measured time savings without controlled comparison.

## Evaluation you can defend
Run `python -m scripts.evaluate`. Read `evaluation_v2.json`. The October cutoff ensures the index contains only cases resolved before evaluation queries. The local baseline has low recommendation coverage, and only 6 of 9 accepted cases match the labeled issue group in this run. This is a meaningful unresolved quality problem, not a success to hide. The older report used leave-one-out and another embedding method, so results are not directly comparable. Tune on a separate validation set, then test once on untouched data; obtain anonymized real service desk cases before claiming business impact.

## 90-second pitch
I upgraded a hackathon IT incident assistant into an evidence-first, API-backed decision support prototype. I separated retrieval, ranking, classification, safety gating and audit storage. Every recommendation is copied from a resolved historical ticket and carries its source ID. The assistant escalates unknown or ambiguous cases rather than inventing a fix, and I separated analyst decision time from actual resolution time. I measured retrieval quality and abstention on a chronological synthetic holdout; the local baseline rejected all twenty no-evidence cases, but coverage and precision need improvement. My next experiment is to compare dense embeddings and cross-encoder ranking on an independent validation and test set, not simply add more tools.

Understand the source, reproduce the results, and state honestly which parts you personally implemented or reviewed.
