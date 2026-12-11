"""Reranker: ask the LLM which similar tickets are really the same problem.

Search finds 20 candidates quickly. The LLM then reads them and gives each one
  - a score from 0 to 10 (10 = certainly the same underlying problem)
  - a short root-cause label, so we can see whether the candidates agree
The best five are kept.

Run from the project root to try it:  python -m src.reranker
"""
from src.llm import ask_json
from src.masking import mask

KEEP_TOP = 5  # how many candidates continue to the evidence gate

PROMPT = """You help an IT service desk find past tickets that match a new ticket.

NEW TICKET:
{ticket}

CANDIDATE PAST TICKETS:
{candidates}

For every candidate give:
- "score": a whole number from 0 to 10. Be strict.
  9-10: the same symptoms, on the same product, in the same situation.
  6-8:  the same product and a similar symptom, but some details differ.
  3-5:  only the product or the general area matches.
  0-2:  unrelated.
  The candidate's root cause must be a believable explanation for the new ticket.
  If the new ticket mentions details that the root cause cannot explain, score 5 or less.
- "cause_label": the root cause in 2 to 5 words. Candidates with the same root cause
  must get exactly the same label. Use "unknown" when no root cause is given.

Reply with JSON in this shape:
{{"results": [{{"ticket_id": "INC00001", "score": 7, "cause_label": "expired certificate"}}]}}
"""


def describe(candidate: dict) -> str:
    """Take one candidate ticket.
    Returns the lines of text the LLM reads about it."""
    root_cause = candidate["root_cause"] or "not known yet (ticket is still open)"
    return (f"- ticket_id: {candidate['ticket_id']}\n"
            f"  title: {candidate['title']}\n"
            f"  description: {mask(candidate['description'])}\n"
            f"  root cause: {root_cause}")


def rerank(text: str, candidates: list[dict]) -> list[dict]:
    """Take the new ticket's text and the candidates from search.
    Returns the best candidates, each with rerank_score and cause_label added, best first."""
    if not candidates:
        return []

    prompt = PROMPT.format(ticket=mask(text),
                           candidates="\n".join(describe(c) for c in candidates))
    reply = ask_json(prompt)

    # Keep only answers about tickets we actually sent.
    answers = {}
    for item in reply.get("results", []):
        if isinstance(item, dict) and "ticket_id" in item:
            answers[item["ticket_id"]] = item

    scored = []
    for candidate in candidates:
        answer = answers.get(candidate["ticket_id"], {})
        try:
            score = int(answer.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        result = dict(candidate)
        result["rerank_score"] = max(0, min(10, score))
        result["cause_label"] = str(answer.get("cause_label") or "unknown").strip().lower()
        scored.append(result)

    scored.sort(key=lambda result: result["rerank_score"], reverse=True)
    return scored[:KEEP_TOP]


if __name__ == "__main__":
    from src.search import search

    query = "Outlook is very slow, other apps are fine"
    print("Query:", query)
    for hit in rerank(query, search(query)):
        print(f"  {hit['ticket_id']}  score {hit['rerank_score']:>2}  "
              f"[{hit['cause_label']}]  {hit['title']}")
