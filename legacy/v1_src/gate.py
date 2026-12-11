"""Evidence gate: decide whether the assistant is allowed to recommend a fix.

It looks at the reranked similar tickets and returns one of four outcomes:
  answered             strong matches that agree on one root cause
  multiple_paths       strong matches that point to different root causes
  needs_clarification  the ticket is too vague to search
  needs_human_review   no match is strong enough

No LLM is used here, only simple rules, so every decision can be explained.

Run from the project root to try it:  python -m src.gate
"""
import re

# A match needs this rerank score (0 to 10) to count as strong.
# Chosen from a 30-ticket check: look-alike tickets scored 6 or less,
# and most true duplicates scored 8 or more, so 7 sits in the gap.
SCORE_THRESHOLD = 7
MIN_SPECIFIC_WORDS = 2   # a ticket with fewer specific words than this is too vague

# Words that say nothing about what the problem actually is.
GENERIC_WORDS = {
    "a", "again", "am", "an", "and", "any", "asap", "broken", "can", "cannot", "cant",
    "check", "computer", "do", "doesnt", "error", "fix", "for", "having", "help", "i",
    "is", "isnt", "issue", "it", "its", "me", "my", "need", "not", "now", "pc", "please",
    "pls", "problem", "something", "still", "system", "the", "this", "to", "urgent",
    "urgently", "with", "work", "working", "wrong",
}


def is_vague(text: str) -> bool:
    """Take the ticket text.
    Returns True when it has too few specific words to search on."""
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    specific_words = words - GENERIC_WORDS
    return len(specific_words) < MIN_SPECIFIC_WORDS


def strong_matches(candidates: list[dict]) -> list[dict]:
    """Take the reranked candidates.
    Returns the resolved ones whose rerank score reaches the threshold."""
    return [candidate for candidate in candidates
            if candidate["status"] == "Resolved"
            and candidate["rerank_score"] >= SCORE_THRESHOLD]


def gate(text: str, candidates: list[dict]) -> str:
    """Take the ticket text and the reranked candidates.
    Returns the outcome: answered, multiple_paths, needs_clarification or needs_human_review."""
    if is_vague(text):
        return "needs_clarification"

    strong = strong_matches(candidates)
    if not strong:
        return "needs_human_review"

    causes = {candidate["cause_label"].strip().lower() for candidate in strong}
    if len(causes) == 1:
        return "answered"
    return "multiple_paths"


if __name__ == "__main__":
    def match(score, cause, status="Resolved"):
        return {"status": status, "rerank_score": score, "cause_label": cause}

    examples = [
        ("One clear cause", "VPN fails with error 809 after Windows update",
         [match(9, "registry key reset"), match(8, "registry key reset"), match(3, "wifi driver")]),
        ("Causes disagree", "VPN disconnects every 10 minutes",
         [match(8, "idle timeout"), match(7, "wifi driver"), match(7, "idle timeout")]),
        ("Vague ticket", "system not working please help",
         [match(4, "unknown")]),
        ("No strong match", "Badge reader at the lab door rejects my card",
         [match(4, "printer driver"), match(2, "password expired")]),
        ("Only open tickets match", "SAP invoice posting hangs at step 3",
         [match(9, "unknown", status="Open"), match(5, "slow database")]),
    ]
    for name, ticket_text, candidates in examples:
        print(f"{name:<24} -> {gate(ticket_text, candidates)}")
