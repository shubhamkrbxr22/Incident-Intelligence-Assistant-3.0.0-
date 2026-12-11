"""Recommender: write the suggested fix, with evidence from past tickets.

The LLM writes the root cause and the steps, but it may only use the strong
matches it is given, and every piece of evidence is checked afterwards:
  - the cited ticket must be one of the strong matches
  - the quote must appear word for word in that ticket's root cause or resolution
Evidence that fails the check is dropped. A path left with no evidence is dropped.

Run from the project root to try it:  python -m src.recommender
"""
from src.gate import strong_matches
from src.llm import ask_json
from src.masking import mask

CLARIFYING_QUESTION = ("Which application or device is affected, what exactly happens "
                       "(any error message), and when did it start?")

PROMPT = """You help an IT service desk analyst resolve a new ticket.

NEW TICKET:
{ticket}

PAST TICKETS THAT WERE RESOLVED (the only evidence you may use):
{evidence}

Write the resolution path for the new ticket. If the past tickets have different root
causes, write one path per root cause, at most three.

Rules:
- Use only what the past tickets say. Do not add steps from your own knowledge.
- "steps": 2 to 5 short steps the analyst should carry out.
- "evidence": for each past ticket that supports the path, give its ticket_id, a "quote"
  copied word for word from its root cause or resolution, and a one-sentence "reason"
  why it matches the new ticket.
- If no past ticket really fits the new ticket, reply with an empty list of paths.

Reply with JSON in this shape:
{{"paths": [{{"root_cause": "...", "steps": ["...", "..."],
  "evidence": [{{"ticket_id": "INC00001", "quote": "...", "reason": "..."}}]}}]}}
"""


def describe(ticket: dict) -> str:
    """Take one past ticket.
    Returns the lines of text the LLM reads about it."""
    return (f"- ticket_id: {ticket['ticket_id']}\n"
            f"  title: {ticket['title']}\n"
            f"  root cause: {ticket['root_cause']}\n"
            f"  resolution: {ticket['resolution']}")


def checked_evidence(evidence: list, strong: dict) -> list[dict]:
    """Take the evidence the LLM wrote and the strong matches by ticket_id.
    Returns only the items whose ticket exists and whose quote is really in that ticket."""
    kept = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        ticket = strong.get(item.get("ticket_id"))
        quote = str(item.get("quote") or "").strip()
        if ticket is None or not quote:
            continue
        if quote in ticket["root_cause"] or quote in ticket["resolution"]:
            kept.append({"ticket_id": ticket["ticket_id"],
                         "quote": quote,
                         "reason": str(item.get("reason") or "")})
    return kept


def recommend(text: str, outcome: str, candidates: list[dict]) -> dict:
    """Take the ticket text, the gate's outcome and the reranked candidates.
    Returns {"paths": [...], "confidence": 0.0 to 1.0, "clarifying_question": text or None}."""
    empty = {"paths": [], "confidence": 0.0, "clarifying_question": None}
    if outcome == "needs_clarification":
        return {**empty, "clarifying_question": CLARIFYING_QUESTION}
    if outcome == "needs_human_review":
        return empty

    strong = {ticket["ticket_id"]: ticket for ticket in strong_matches(candidates)}
    prompt = PROMPT.format(ticket=mask(text),
                           evidence="\n".join(describe(t) for t in strong.values()))
    reply = ask_json(prompt)

    paths = []
    for path in reply.get("paths") or []:
        if not isinstance(path, dict):
            continue
        evidence = checked_evidence(path.get("evidence") or [], strong)
        if evidence:  # no checked evidence, no recommendation
            paths.append({"root_cause": str(path.get("root_cause") or ""),
                          "steps": [str(step) for step in path.get("steps") or []],
                          "evidence": evidence})
    if not paths:
        return empty

    # Confidence = average rerank score of the tickets actually cited, as 0.0 to 1.0.
    cited = {item["ticket_id"] for path in paths for item in path["evidence"]}
    average = sum(strong[ticket_id]["rerank_score"] for ticket_id in cited) / len(cited)
    return {"paths": paths, "confidence": round(average / 10, 2), "clarifying_question": None}


if __name__ == "__main__":
    import json

    from src.gate import gate
    from src.reranker import rerank
    from src.search import search

    query = "Outlook is very slow, other apps are fine"
    top = rerank(query, search(query))
    outcome = gate(query, top)
    print("Query:  ", query)
    print("Outcome:", outcome)
    print(json.dumps(recommend(query, outcome, top), indent=2))
