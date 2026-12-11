"""Evaluate the whole assistant on a sample of tickets.

Three groups of tickets are sent through analyze():
  known        60 past tickets, each one left out of the search while it is tested.
               The right answer is known: labels, and which tickets share its issue.
  no evidence  20 tickets whose real duplicates are all restricted, so nothing in the
               index can honestly answer them. The assistant should hand them off.
  vague        10 tickets with no usable detail. The assistant should ask a question.

Run from the project root:  python -m scripts.eval_full     (about 5 minutes)
"""
import time
from concurrent.futures import ThreadPoolExecutor

from src.data import load_tickets
from src.pipeline import analyze
from src.search import get_index

KNOWN_STEP = 15  # take every 15th searchable ticket: 60 tickets
LABELS = ["category", "subcategory", "priority", "assignment_group"]
VAGUE_TICKETS = [
    "system not working", "need help urgently", "it is broken again", "please check my issue",
    "not working pls fix", "something is wrong with my computer", "error", "help",
    "having a problem", "still not working please help asap",
]


def run(ticket: dict, exclude_id: str | None = None) -> dict:
    """Take a ticket and send it through the assistant.
    Returns the result with the seconds it took added."""
    start = time.time()
    result = analyze({"title": ticket["title"], "description": ticket["description"]},
                     save=False, exclude_id=exclude_id)
    result["seconds"] = time.time() - start
    return result


def cited_ids(result: dict) -> set:
    """Take a result. Returns the ticket IDs its recommendation cites."""
    return {item["ticket_id"]
            for path in result["recommendation"]["paths"] for item in path["evidence"]}


def percent(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "0/0"


if __name__ == "__main__":
    tickets = load_tickets()
    group_of = {ticket["ticket_id"]: ticket["issue_group"] for ticket in tickets}
    searchable = get_index()["tickets"]  # also builds the index before the threads start

    known = searchable[::KNOWN_STEP]
    restricted = [ticket for ticket in tickets if ticket["is_restricted"]]
    no_evidence = restricted[::5]  # one ticket from each of the 20 restricted issue groups
    vague = [{"title": text, "description": ""} for text in VAGUE_TICKETS]

    with ThreadPoolExecutor(5) as pool:  # five tickets at a time, to save waiting
        known_results = list(pool.map(lambda t: run(t, exclude_id=t["ticket_id"]), known))
        no_evidence_results = list(pool.map(run, no_evidence))
        vague_results = list(pool.map(run, vague))

    total = len(known)
    print(f"KNOWN TICKETS ({total})")
    print("Classification accuracy")
    for label in LABELS:
        right = sum(result["classification"][label] == ticket[label]
                    for ticket, result in zip(known, known_results))
        print(f"  {label:<17} {percent(right, total)}")

    top1 = sum(group_of[result["similar"][0]["ticket_id"]] == ticket["issue_group"]
               for ticket, result in zip(known, known_results))
    print(f"Top similar ticket is a true duplicate   {percent(top1, total)}")

    recommended = correct = 0
    outcomes = {}
    for ticket, result in zip(known, known_results):
        outcomes[result["outcome"]] = outcomes.get(result["outcome"], 0) + 1
        if result["recommendation"]["paths"]:
            recommended += 1
            correct += any(group_of[ticket_id] == ticket["issue_group"]
                           for ticket_id in cited_ids(result))
    print(f"Outcomes                                 {outcomes}")
    print(f"Tickets that got a recommendation        {percent(recommended, total)}")
    print(f"Recommendations citing a true duplicate  {percent(correct, recommended)}")
    seconds = [result["seconds"] for result in known_results]
    print(f"Seconds per ticket                       mean {sum(seconds) / total:.1f}, "
          f"slowest {max(seconds):.1f}")

    handed_off = sum(result["outcome"] == "needs_human_review" for result in no_evidence_results)
    print(f"\nNO-EVIDENCE TICKETS ({len(no_evidence)})")
    print(f"Correctly handed to a human              {percent(handed_off, len(no_evidence))}")
    for ticket, result in zip(no_evidence, no_evidence_results):
        if result["outcome"] != "needs_human_review":
            print(f"  wrongly answered: {ticket['ticket_id']} {ticket['title']} "
                  f"(cited {', '.join(sorted(cited_ids(result)))})")

    asked = sum(result["outcome"] == "needs_clarification" for result in vague_results)
    print(f"\nVAGUE TICKETS ({len(vague)})")
    print(f"Correctly asked a clarifying question    {percent(asked, len(vague))}")
