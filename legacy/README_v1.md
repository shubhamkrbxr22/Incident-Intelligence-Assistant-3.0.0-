# Intelligent IT Ticket Analysis and Resolution Assistant

**One ticket in, an evidence-backed recommendation and an audit record out.**

An IT service-desk assistant. For a new ticket it predicts the labels (category, subcategory, priority, assignment group), finds similar past tickets, and suggests a fix, but only when resolved past tickets prove it. Every suggestion cites the ticket it came from with a word-for-word quote. When the evidence is weak or the ticket is vague, it asks a question or hands the ticket to a human instead of guessing. The analyst always decides.

> **Portfolio project maintained by [Shubham Kumar](https://github.com/shubhamkrbxr22).** The ticket data is synthetic.

---

## Contents
[Problem and solution](#problem-and-solution) · [Demo](#demo) · [Architecture](#architecture) · [Requirements coverage](#requirements-coverage) · [Tech stack](#tech-stack) · [Dataset](#dataset) · [Setup and run](#setup-and-run) · [API](#api) · [Evaluation](#evaluation) · [Worked examples](#worked-examples) · [Design decisions](#design-decisions-and-trade-offs) · [Responsible AI](#security-and-responsible-ai) · [Limitations](#assumptions-and-known-limitations) · [Future work](#future-work) · [Project structure](#project-structure) · [Maintainer](#maintainer)

---

## Problem and solution

**Problem.** Service desks see the same issues again and again, but each analyst re-diagnoses them from scratch. Tickets get mislabelled and sent to the wrong team, and the fix that worked last time sits unread in an old ticket. A plain chatbot doesn't help much here: it can invent a fix that sounds right but isn't, and it may leak personal data to an external model.

**Solution.** A pipeline that grounds recommendations in historical ticket evidence (synthetic in this prototype):

1. **Mask** emails, phone numbers and employee IDs before any model call.
2. **Search** 900 past tickets with hybrid keyword + meaning search.
3. **Classify** the ticket from its 5 nearest neighbours, using only allowed labels.
4. **Rerank** the top 20 with an LLM (score 0–10 plus a root-cause label) and keep the best 5.
5. **Gate** with plain rules: answer, offer several paths, ask a question, or send to a human.
6. **Recommend** steps that cite past tickets. Every quote is checked against the source ticket.
7. **Record** everything in SQLite for audit, analyst feedback and MTTR (mean time to resolve).

---

## Demo

Launch the Streamlit interface from the project root:

```powershell
streamlit run ui/app.py
```

The interface supports sample demo responses without an API key and live analysis with a configured key. It includes ticket submission, evidence cards, feedback and an MTTR page.

The end-to-end pipeline also runs from the command line (needs an OpenAI key):

```powershell
python -m src.pipeline
```

It analyses three sample tickets (a clear one, a vague one, one with no match) and prints labels, outcome, cited causes or the clarifying question.

---

## Architecture

```mermaid
flowchart TD
    T["New ticket<br/>title, description, filters"] --> M["1. mask()<br/>masking.py"]
    KB[("tickets_all.csv<br/>1,000 tickets<br/>900 indexed, 100 restricted left out")] --> S
    M --> S["2. search()<br/>search.py<br/>BM25 + embeddings, rank fusion k=60"]
    S -->|top 5| C["3. classify()<br/>classifier.py<br/>labels checked against taxonomy"]
    S -->|top 20| R["4. rerank()<br/>reranker.py<br/>LLM score 0-10 + cause label, keep 5"]
    R --> G{"5. gate()<br/>gate.py<br/>rules, no LLM"}
    G -->|"strong, one cause"| A["answered"]
    G -->|"strong, causes differ"| MP["multiple_paths"]
    G -->|vague| NC["needs_clarification<br/>fixed question"]
    G -->|weak| HR["needs_human_review<br/>no recommendation"]
    A --> REC["6. recommend()<br/>recommender.py<br/>quotes verified word for word"]
    MP --> REC
    REC -->|no verified evidence| HR
    C --> OUT
    REC --> OUT["result dict"]
    NC --> OUT
    HR --> OUT
    OUT --> DB[("7. store.py · SQLite<br/>analyses, evidence, feedback, ticket_timing")]
    DB --> FB["save_feedback()<br/>useful / incorrect / unresolved"]
    DB --> MTTR["mttr_report()<br/>manual vs assisted hours"]
```

`analyze(ticket)` in [src/pipeline.py](src/pipeline.py) runs the steps in this order and returns one result dict: `ticket`, `classification`, `similar`, `outcome`, `recommendation`, `timestamps` (and `analysis_id` when saved). LLM calls go through one helper, `ask_json()` in [src/llm.py](src/llm.py).

---

## Requirements coverage

> The requirement IDs come from the project architecture diagram and are also used in [docs/evaluation_report.md](docs/evaluation_report.md).

| ID | Requirement (short) | Where it is implemented |
|---|---|---|
| FR-01 | Classify category, subcategory, priority, assignment group | `classify()` in [src/classifier.py](src/classifier.py) |
| FR-02 | Find similar past tickets and rank them | `search()` in [src/search.py](src/search.py), `rerank()` in [src/reranker.py](src/reranker.py) |
| FR-03, FR-04 | Recommend resolution steps with cited evidence; one path or up to three | `recommend()` and `checked_evidence()` in [src/recommender.py](src/recommender.py) |
| FR-05 | Refuse to guess: ask a question or escalate when evidence is weak | `gate()` in [src/gate.py](src/gate.py); pipeline downgrade to `needs_human_review` in [src/pipeline.py](src/pipeline.py) |
| FR-06 | Analyst feedback on each match and on the recommendation | `save_feedback()` in [src/store.py](src/store.py) · Streamlit feedback controls |
| FR-07 | Filters (application, category, subcategory, status, assignment group, environment, date range) | `passes_filters()` in [src/search.py](src/search.py) |
| FR-08 | Audit record of input, labels, evidence, recommendation, decision | `save_analysis()` and `get_analysis()` in [src/store.py](src/store.py) |
| FR-09 | MTTR: manual vs assisted | `mttr_report()` in [src/store.py](src/store.py) · Streamlit MTTR page |

---

## Tech stack

| Choice | Why |
|---|---|
| Python 3.11+ | One language for data, ML and UI; `datetime.fromisoformat` reads both CSV and ISO-UTC timestamps. |
| OpenAI `gpt-4o-mini` (JSON mode, temperature 0) | Cheap, fast, and returns valid JSON; temperature 0 reduces output variability but does not guarantee identical results. The model name is one constant in `src/llm.py`. |
| OpenAI `text-embedding-3-small` | Finds tickets with the same meaning in different words; vectors are cached locally. |
| `rank_bm25` | Keyword ranking catches exact tokens such as error codes and product names. |
| NumPy | Cosine similarity over 900 vectors is a single matrix product, so no vector database is needed. |
| SQLite (`sqlite3`) | Zero setup, one file, transactions; enough for an audit log and feedback. |
| FastAPI + Uvicorn | HTTP API for analysis, feedback, audit records and MTTR. |
| Pydantic | Typed request models and input validation for API requests. |
| Streamlit | Interactive ticket analysis, demo mode, feedback and MTTR dashboard. |
| pytest | Tests fake the LLM and embeddings, so they run offline with no key. |

---

## Dataset

[data/tickets_all.csv](data/tickets_all.csv): **1,000 synthetic IT incident tickets** (`INC00001`–`INC01000`), created between 2026-01-01 and 2026-11-30. Emails use `@example.com` and phone numbers use `+91-90000-xxxxx`, all placeholders.

| Fact | Value |
|---|---|
| Columns (16) | ticket_id, title, description, category, subcategory, priority, application, environment, assignment_group, status, root_cause, resolution, created_at, resolved_at, issue_group, is_restricted |
| Categories | 5 (Access, Application, Configuration, Hardware, Network), 200 each, with 3 subcategories each (15 total) |
| Priority | P1 100 · P2 250 · P3 400 · P4 250 |
| Assignment groups | 6 (Desktop Support, Network Ops, Application Support, Identity and Access, Platform Engineering, Service Desk) |
| Status | 850 Resolved · 150 Open (no root cause or resolution yet) |
| Restricted | 100 tickets (20 whole issue groups), kept out of search, prompts and the screen |
| Searchable | 900 (of which 138 are Open; only Resolved tickets can be cited) |
| `issue_group` | 200 groups of 5 true duplicates (same problem, root cause and resolution). **Used only to score the evaluation**; search never sees it. |
| Personal data | 43 descriptions contain an email, phone number or employee ID (used to test masking) |

---

## Setup and run

**Needs:** Python 3.11 or newer (tested on 3.13), and an OpenAI API key for anything that calls the model.

```powershell
git clone https://github.com/shubhamkrbxr22/AI-IT-Ticket-Assistant.git
cd AI-IT-Ticket-Assistant
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS/Linux use `python3 -m venv .venv`, `source .venv/bin/activate` and `cp .env.example .env`.

Then open `.env` and set the one variable it holds (never commit this file; it is git-ignored):

```dotenv
OPENAI_API_KEY=
```

### Runs without a key

| Command | What you see |
|---|---|
| `python -m pytest -q` | Run automated tests; LLM and embeddings are mocked |
| `python -m src.gate` | The four gate outcomes on five hand-made cases |
| `python -m src.masking` | A ticket before and after masking |
| `python -m src.classifier` | Labels for a VPN ticket. With no key it falls back to the neighbours' vote and logs a warning |
| `python -m src.store` | Saves a sample analysis, reads it back, prints the MTTR report |
| `streamlit run ui/app.py` | Interactive demo mode |
| `uvicorn src.api.main:app --reload` | API on http://127.0.0.1:8000, docs at `/docs` |

### Needs a key

| Command | What it does |
|---|---|
| `python -m src.llm` | Smoke test: prints `{'ok': True}` |
| `python -m src.search` | Top 5 similar tickets for a VPN query, with and without a filter. The first run embeds 900 tickets and caches them in `data/ticket_vectors.npy` |
| `python -m src.reranker` | Reranked candidates with scores and cause labels |
| `python -m src.recommender` | Outcome plus a cited recommendation for one query |
| `python -m src.pipeline` | The full pipeline on three sample tickets |
| `python -m scripts.eval_retrieval` | Leave-one-out retrieval evaluation (BM25, vector, hybrid), no LLM calls |
| `python -m scripts.eval_full` | The whole assistant on 90 tickets (about 5 minutes) |

---

## API

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | Service status |
| POST | `/analyze` | Ticket classification, similar tickets and recommendation |
| POST | `/feedback` | Store analyst feedback |
| GET | `/analysis/{analysis_id}` | Full audit record |
| GET | `/mttr` | Manual baseline and assisted timing report |

Interactive API documentation is available at `http://127.0.0.1:8000/docs`.

---

## Evaluation

**Method.** Leave-one-out: a ticket is removed from the index and sent in as if it were new. The assistant is right when it finds tickets from the same `issue_group`, the answer key that the system never sees. Full details and per-outcome tables: **[docs/evaluation_report.md](docs/evaluation_report.md)**.

| Test | Tickets | Uses the LLM | Command |
|---|---|---|---|
| Retrieval | all 900 searchable | no | `python -m scripts.eval_retrieval` |
| Full assistant | 90: 60 known, 20 with no evidence in the index, 10 vague | yes | `python -m scripts.eval_full` |

**Results** (from the evaluation report; they need an API key to reproduce and were not re-run for this README)

| Question | Result |
|---|---|
| Is a true duplicate in the top 5 search results? | 96.2% of 900 tickets (Recall@20 99.7%, MRR 0.871) |
| Is the top result a true duplicate after reranking? | 58 / 60 (97%), up from 80% with search alone |
| Are the labels right? | Category 98% · subcategory 95% · assignment group 93% · priority 82% |
| When it recommends a fix, does it cite a true duplicate? | 58 / 58 (100% of recommendations for known tickets) |
| Does every recommendation carry verified evidence? | Yes. Quotes that are not word for word in the cited ticket are dropped |
| Does it ask when the ticket is vague? | 10 / 10 |
| Does it hand off when the index holds no evidence? | **12 / 20**, the main weakness (see limitations) |
| Speed | about 11 s per ticket on average, 23 s at the slowest |

**Retrieval by method** (900 tickets)

| Method | Recall@1 | Recall@5 | Recall@20 | MRR |
|---|---|---|---|---|
| BM25 keywords | 62.2% | 86.4% | 96.9% | 0.727 |
| Embeddings | 83.7% | 97.9% | 99.8% | 0.896 |
| **Hybrid, embeddings 2:1 (used)** | 80.2% | 96.2% | 99.7% | 0.871 |

**Privacy:** `tests/test_privacy.py` records every text sent to OpenAI by search, rerank and recommend, and fails if an email, phone number or employee ID gets through. The original evaluation notes report that the test fails when masking is removed.

**MTTR baseline** (`mttr_report()`, 850 resolved tickets): **37.8 h** overall · P1 2.6 h · P2 7.9 h · P3 35.6 h · P4 85.8 h. The data has no separate diagnosis time, so the saving can't be measured on it. In use, the system records created, recommended and decided times per ticket.

> Assisted timing requires actual analyst feedback. No measured end-to-end resolution-time improvement is claimed.

---

## Worked examples

Real output from commands that run without a key:

**Masking** (`python -m src.masking`)
```text
Before: ... Please reach me at neha.j@example.com or +91-90000-00011, my employee ID is EMP-0192.
After:  ... Please reach me at [EMAIL] or [PHONE], my employee ID is [EMP_ID].
```
Ticket IDs (`INC00072`) and dates (`2026-09-25 17:08`) in the same sentence are left untouched.

**Evidence gate** (`python -m src.gate`)
```text
One clear cause          -> answered
Causes disagree          -> multiple_paths
Vague ticket             -> needs_clarification
No strong match          -> needs_human_review
Only open tickets match  -> needs_human_review
```

**Classifier without an LLM** (`python -m src.classifier`, no key): new ticket *"VPN keeps dropping in the hotel and SAP disconnects…"* with 5 hand-picked VPN neighbours:
```json
{"category": "Network", "subcategory": "VPN", "priority": "P2", "assignment_group": "Network Ops",
 "confidence": {"category": 1.0, "subcategory": 1.0, "priority": 0.6, "assignment_group": 0.8}}
```
Priority confidence is 0.6 because 3 of the 5 neighbours are P2.

**A known failure** (from the evaluation report): *"Locked out of Payroll"* (true cause: wrong password entered three times) has no duplicate in the index, because its group is restricted. It was still answered from a past ticket about a stuck Payroll session: same application, similar symptom, different root cause.

Further examples: [docs/examples.md](docs/examples.md).

---

## Design decisions and trade-offs

| Decision | Instead of | Because |
|---|---|---|
| Hybrid search, embeddings weighted 2:1 | Embeddings only | Embeddings alone score slightly higher on Recall@5 (97.9% vs 96.2%), but keywords catch exact error codes and product names, and at 20 results (what the reranker reads) the two are equal. The 2:1 weight was tuned on the same data, so it should be re-checked on real tickets. |
| Rules-based evidence gate | LLM deciding whether to answer | Every refusal can be explained ("no match scored 7+"). The threshold of 7 was chosen from measured scores. |
| Confidence = share of the 5 neighbours that agree | Asking the LLM how sure it is | Self-reported LLM confidence is not calibrated; neighbour agreement is evidence you can check. |
| Invented labels replaced by the neighbours' most common label | Trusting the LLM's labels | The LLM can hallucinate labels; the subcategory must also belong to the chosen category. |
| Quotes verified word for word against the cited ticket | Trusting the LLM's citations | Stops invented evidence. A path with no verified quote is dropped, and the outcome becomes `needs_human_review`. |
| One rerank call for all 20 candidates | One call per candidate | 1 call instead of 20: lower cost and latency, and consistent scoring. |
| Classifier falls back to the neighbours' vote if the LLM fails | Failing the request | The system still labels tickets with no key, no network or broken JSON. |
| SQLite, JSON columns | A server database or ORM | No separate database server to configure; one transaction per analysis keeps records whole. |
| Plain functions and dicts, ≤ 30 lines each, every file runnable | Classes and frameworks | Easy to read, review and demo step by step. |

---

## Security and responsible AI

- **Masking before every model call:** query, indexed tickets, rerank and recommend prompts. Tested in `tests/test_privacy.py`.
- **Restricted tickets** (`is_restricted`) are removed before indexing, so they never reach search, prompts or the screen.
- **The answer key is hidden:** `issue_group` is stripped from search results and used only by the evaluation.
- **Only resolved tickets** can back a recommendation, and every quote is verified.
- **It says no when it should:** vague tickets get a clarifying question, and weak evidence gets a human hand-off with no recommendation.
- **The analyst decides:** the assistant never changes a ticket. Feedback (useful / incorrect / unresolved) is stored per match and per recommendation.
- **Auditable:** each analysis stores input, labels, candidates with ranks and scores, cited evidence, outcome, recommendation and timings.
- **Secrets:** the API key lives only in the git-ignored `.env`. The vector cache and database are git-ignored too.

---

## Assumptions and known limitations

**Assumptions**
- The tickets are synthetic and their labels are correct. Real data would need cleaning.
- Masked text may be sent to OpenAI.
- Every recommendation is reviewed by a human analyst before anything is done.

**Limitations**
- **Look-alikes:** when the index holds no true duplicate, a past ticket with the same application and a similar symptom can still pass the gate. 8 of 20 such tickets got a recommendation with the wrong root cause. The analyst sees the cited quote and can mark it incorrect.
- **Tuned and scored on the same data:** the fusion weight and the gate threshold (7) were chosen on the tickets they are evaluated on. The full test uses 90 tickets, so results can move a few points on another sample.
- **Synthetic data:** duplicates within a group are closer than real tickets would be, so real accuracy will be lower.
- **MTTR is an estimate:** manual time ends at *resolution*, assisted time ends at the *analyst's decision*. The report says so in its `note` field.
- Live model calls require an OpenAI API key; sample demo mode remains available without one.
- The vagueness check is a word list. It caught 10 of 10 vague tickets in the evaluation; unusual vague phrasings may slip through.
- Prompts mask descriptions but not `title`, `root_cause` or `resolution`. These hold no personal data in this dataset, but masking them needs a citation-aware design (quotes are checked against unmasked text).

---

## Future work

- Expand Pydantic constraints and add automated edge-case tests.
- Add continuous integration with GitHub Actions.
- Reduce look-alike answers: a stricter threshold, or lower the score of tickets that analysts marked incorrect before.
- Better priority prediction (82%): priority depends on business impact that the text often doesn't state.
- A local embedding model option, so no ticket text leaves the network.

---

## Project structure

```text
AI-IT-Ticket-Assistant/
├── data/
│   └── tickets_all.csv        # 1,000 synthetic tickets
├── docs/
│   ├── evaluation_report.md   # method, results, weaknesses
│   └── examples.md            # worked examples
├── scripts/
│   ├── eval_retrieval.py      # leave-one-out Recall@k and MRR (no LLM)
│   └── eval_full.py           # whole assistant on 90 tickets
├── src/
│   ├── pipeline.py            # analyze(ticket): runs every step in order
│   ├── masking.py             # hide emails, phones, employee IDs
│   ├── data.py                # load tickets, drop restricted, allowed labels
│   ├── embeddings.py          # OpenAI embeddings + fingerprinted cache
│   ├── search.py              # hybrid search + filters
│   ├── classifier.py          # labels from 5 neighbours, checked against taxonomy
│   ├── reranker.py            # LLM scores 20 candidates, keeps 5
│   ├── gate.py                # evidence gate: 4 outcomes, no LLM
│   ├── recommender.py         # cited steps, quotes verified
│   ├── llm.py                 # ask_json(): JSON reply, one retry
│   ├── store.py               # SQLite audit, feedback, MTTR report
│   └── api/main.py            # FastAPI routes and Pydantic models
├── ui/
│   ├── app.py                 # Streamlit interface
│   ├── components/            # input, evidence and feedback controls
│   ├── pages/                 # MTTR dashboard
│   └── samples/               # sample demo responses
├── tests/                     # automated tests
├── .env.example               # OPENAI_API_KEY=
└── requirements.txt
```

Each `src/` file runs by itself with `python -m src.<name>`.

---

## Maintainer

**Shubham Kumar** — Project maintainer

- Pydantic data validation
- Automated testing with pytest
- Manual functional and edge-case testing

GitHub: [shubhamkrbxr22](https://github.com/shubhamkrbxr22)

