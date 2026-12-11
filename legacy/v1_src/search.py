"""Hybrid search: find the past tickets most similar to a new ticket.

Two rankings are combined:
  - BM25 keyword ranking (good at exact words such as error codes and product names)
  - embedding ranking (good at the same meaning written in different words),
    using the OpenAI embedding model in src/embeddings.py

Run from the project root to try it:  python -m src.search
"""
import re

import numpy as np
from rank_bm25 import BM25Okapi

from src.data import indexable, load_tickets
from src.embeddings import embed, embed_tickets
from src.masking import mask

RRF_K = 60          # constant used by reciprocal rank fusion
VECTOR_WEIGHT = 2   # embeddings count twice as much as keywords (see scripts/eval_retrieval.py)
DEFAULT_TOP_K = 20  # how many similar tickets to return

# Filters that must match one of the chosen values exactly.
EXACT_FILTERS = ["application", "category", "subcategory", "status",
                 "assignment_group", "environment"]
# Field that is only for evaluation and must never reach a model or the screen.
HIDDEN_FIELD = "issue_group"

_index = None  # built once, on the first search


def tokenize(text: str) -> list[str]:
    """Take any text.
    Returns its lowercase words and numbers as a list."""
    return re.findall(r"[a-z0-9]+", text.lower())


def ticket_text(ticket: dict) -> str:
    """Take a ticket.
    Returns the text we search on: title plus description, with personal data masked
    (this text is sent to the embedding API)."""
    return mask(ticket["title"] + " " + ticket["description"])


def build_index() -> dict:
    """Load the searchable tickets and build both indexes.
    Returns a dict with the tickets, the BM25 index and the ticket vectors."""
    tickets = indexable(load_tickets())  # restricted tickets are left out here
    texts = [ticket_text(ticket) for ticket in tickets]
    return {
        "tickets": tickets,
        "bm25": BM25Okapi([tokenize(text) for text in texts]),
        "vectors": embed_tickets(texts),
    }


def get_index() -> dict:
    """Returns the index, building it the first time it is needed."""
    global _index
    if _index is None:
        _index = build_index()
    return _index


def passes_filters(ticket: dict, filters: dict) -> bool:
    """Take a ticket and the chosen filters.
    Returns True when the ticket matches every filter that was set."""
    for field in EXACT_FILTERS:
        allowed = filters.get(field)
        if allowed and ticket[field] not in allowed:
            return False
    created_day = ticket["created_at"][:10]  # "YYYY-MM-DD"
    if filters.get("date_from") and created_day < filters["date_from"]:
        return False
    if filters.get("date_to") and created_day > filters["date_to"]:
        return False
    return True


def ranks(rows: list[int], scores: np.ndarray) -> dict:
    """Take row numbers and a score for every row.
    Returns {row: rank}, where rank 1 is the highest score."""
    ordered = sorted(rows, key=lambda row: scores[row], reverse=True)
    return {row: position for position, row in enumerate(ordered, start=1)}


def search(text: str, filters: dict | None = None, k: int = DEFAULT_TOP_K,
           exclude_id: str | None = None, method: str = "hybrid",
           query_vector: np.ndarray | None = None) -> list[dict]:
    """Take the new ticket's text, optional filters and how many results to return.
    Returns the k most similar tickets, each with bm25_rank, vector_rank and fused_score.

    filters example: {"environment": ["Production"], "date_from": "2026-06-01"}
    exclude_id leaves one ticket out (used in evaluation).
    method is "hybrid", "bm25" or "vector" (used to compare the three).
    query_vector skips the embedding call when the vector is already known (evaluation).
    """
    text = mask(text)  # nothing personal leaves the system
    index = get_index()
    tickets = index["tickets"]
    filters = filters or {}

    rows = [row for row, ticket in enumerate(tickets)
            if ticket["ticket_id"] != exclude_id and passes_filters(ticket, filters)]
    if not rows:
        return []

    bm25_scores = index["bm25"].get_scores(tokenize(text))
    if query_vector is None:
        query_vector = embed([text])[0]
    vector_scores = index["vectors"] @ query_vector

    bm25_rank = ranks(rows, bm25_scores)
    vector_rank = ranks(rows, vector_scores)

    def fused_score(row: int) -> float:
        return 1 / (RRF_K + bm25_rank[row]) + VECTOR_WEIGHT / (RRF_K + vector_rank[row])

    if method == "bm25":
        ordered = sorted(rows, key=lambda row: bm25_rank[row])
    elif method == "vector":
        ordered = sorted(rows, key=lambda row: vector_rank[row])
    else:
        ordered = sorted(rows, key=fused_score, reverse=True)

    results = []
    for row in ordered[:k]:
        result = {field: value for field, value in tickets[row].items()
                  if field != HIDDEN_FIELD}
        result["bm25_rank"] = bm25_rank[row]
        result["vector_rank"] = vector_rank[row]
        result["fused_score"] = round(fused_score(row), 4)
        results.append(result)
    return results


if __name__ == "__main__":
    query = "VPN keeps disconnecting when I work from home"
    print("Query:", query)
    for hit in search(query, k=5):
        print(f"  {hit['ticket_id']}  bm25 #{hit['bm25_rank']:<3} vector #{hit['vector_rank']:<3} "
              f"fused {hit['fused_score']}  [{hit['subcategory']}] {hit['title']}")

    print("\nSame query, Production tickets only:")
    for hit in search(query, filters={"environment": ["Production"]}, k=5):
        print(f"  {hit['ticket_id']}  {hit['environment']:<10} [{hit['subcategory']}] {hit['title']}")
