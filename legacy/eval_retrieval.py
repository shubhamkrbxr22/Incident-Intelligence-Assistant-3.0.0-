"""Measure how well search finds true duplicates.

Method (leave-one-out): each searchable ticket is used as the query, with itself
removed from the results. A result is correct when it has the same issue_group
as the query. issue_group is only used here, to score; search never sees it.

Run from the project root:  python -m scripts.eval_retrieval
"""
from src.data import load_tickets
from src.search import get_index, search, ticket_text

METHODS = ["bm25", "vector", "hybrid"]
TOP_K = 20  # how deep we look for the first correct result


def first_correct_position(results: list[dict], query_group: str, group_of: dict) -> int | None:
    """Take the ranked results for one query.
    Returns the position (1 = top) of the first true duplicate, or None if there is none."""
    for position, result in enumerate(results, start=1):
        if group_of[result["ticket_id"]] == query_group:
            return position
    return None


def evaluate(method: str, group_of: dict) -> dict:
    """Take a search method name.
    Returns its scores over every searchable ticket, plus the tickets it missed."""
    index = get_index()
    positions, missed = [], []
    for row, ticket in enumerate(index["tickets"]):
        results = search(ticket_text(ticket), k=TOP_K, exclude_id=ticket["ticket_id"],
                         method=method, query_vector=index["vectors"][row])
        position = first_correct_position(results, group_of[ticket["ticket_id"]], group_of)
        positions.append(position)
        if position is None or position > 5:
            missed.append(ticket["ticket_id"])

    total = len(positions)
    return {
        "queries": total,
        "recall_at_1": sum(p is not None and p <= 1 for p in positions) / total,
        "recall_at_5": sum(p is not None and p <= 5 for p in positions) / total,
        "recall_at_20": sum(p is not None for p in positions) / total,
        "mrr": sum(1 / p for p in positions if p is not None) / total,
        "missed_top_5": missed,
    }


if __name__ == "__main__":
    group_of = {ticket["ticket_id"]: ticket["issue_group"] for ticket in load_tickets()}

    print(f"{'method':<8} {'queries':>7} {'Recall@1':>9} {'Recall@5':>9} {'Recall@20':>10} {'MRR':>6}")
    scores = {}
    for method in METHODS:
        scores[method] = evaluate(method, group_of)
        s = scores[method]
        print(f"{method:<8} {s['queries']:>7} {s['recall_at_1']:>9.1%} {s['recall_at_5']:>9.1%} "
              f"{s['recall_at_20']:>10.1%} {s['mrr']:>6.3f}")

    missed = scores["hybrid"]["missed_top_5"]
    print(f"\nHybrid: {len(missed)} tickets have no true duplicate in the top 5.")
    print("First ten:", ", ".join(missed[:10]))
