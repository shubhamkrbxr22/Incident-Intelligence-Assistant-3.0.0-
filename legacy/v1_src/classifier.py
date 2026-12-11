"""Label a new ticket (category, subcategory, priority, assignment group) using similar past tickets.

The LLM picks the labels; the neighbours keep it honest:
  - a label the LLM invents is replaced by the most common label among the neighbours,
  - confidence is how many of the five neighbours agree, never the LLM's own guess.

Run from the project root to try it:  python -m src.classifier
"""
import logging
from collections import Counter

from src.data import load_tickets, taxonomy
from src.llm import ask_json
from src.masking import mask

NEIGHBOUR_COUNT = 5  # confidence = agreeing neighbours / NEIGHBOUR_COUNT
LABEL_FIELDS = ["category", "subcategory", "priority", "assignment_group"]
TAXONOMY_KEYS = {  # label field -> its key in src.data.taxonomy()
    "category": "categories",
    "subcategory": "subcategories",
    "priority": "priorities",
    "assignment_group": "assignment_groups",
}

logger = logging.getLogger(__name__)
_labels = None  # read from the CSV once, on first use


def allowed_labels() -> dict:
    """Takes nothing; reads the allowed labels from data/tickets_all.csv the first time.
    Returns {"category": [...], "subcategory": [...], "priority": [...], "assignment_group": [...], "subcategories_by_category": {...}}."""
    global _labels
    if _labels is None:
        all_labels = taxonomy(load_tickets())
        _labels = {field: all_labels[key] for field, key in TAXONOMY_KEYS.items()}
        _labels["subcategories_by_category"] = all_labels["subcategories_by_category"]
    return _labels


def describe_neighbour(number: int, neighbour: dict) -> str:
    """Takes a neighbour's position (1-5) and the neighbour ticket.
    Returns it as a few masked lines of text for the prompt."""
    labels = ", ".join(f"{field}={neighbour.get(field, '')}" for field in LABEL_FIELDS)
    return (
        f"Similar ticket {number}:\n"
        f"  Title: {mask(neighbour.get('title', ''))}\n"
        f"  Description: {mask(neighbour.get('description', ''))}\n"
        f"  Labels: {labels}"
    )


def build_prompt(text: str, neighbours: list[dict]) -> str:
    """Takes the new ticket's text and its similar past tickets.
    Returns the prompt: allowed labels, the labelled neighbours, then the masked new ticket."""
    labels = allowed_labels()
    allowed = "\n".join(f"- {field}: {', '.join(labels[field])}" for field in LABEL_FIELDS)
    examples = "\n\n".join(describe_neighbour(i, n) for i, n in enumerate(neighbours, start=1))
    return (
        "Classify the new IT support ticket. Use ONLY these allowed labels:\n"
        f"{allowed}\n\n"
        "The subcategory must belong to the chosen category. "
        "Priority: P1 = many users or a critical business process down, P4 = minor or a request.\n\n"
        f"Past tickets that look similar, with their correct labels:\n\n{examples}\n\n"
        f"New ticket:\n{mask(text)}\n\n"
        'Reply as JSON: {"category": "...", "subcategory": "...", "priority": "...", "assignment_group": "..."}'
    )


def most_common_label(neighbours: list[dict], field: str, allowed: list[str]) -> str | None:
    """Takes the neighbours, a label field and the values allowed for it.
    Returns the allowed value most neighbours have (ties go to the most similar), or None if none fit."""
    values = [n.get(field) for n in neighbours if n.get(field) in allowed]
    return Counter(values).most_common(1)[0][0] if values else None


def match_allowed(value, allowed: list[str]) -> str | None:
    """Takes a label from the LLM and the allowed values.
    Returns the allowed value it means (ignoring case and spaces), or None if it is not allowed."""
    by_lowercase = {label.lower(): label for label in allowed}
    return by_lowercase.get(str(value).strip().lower()) if value is not None else None


def fix_labels(answer: dict, neighbours: list[dict]) -> dict:
    """Takes the LLM's answer and the neighbours.
    Returns one allowed label per field; anything invented is replaced by the neighbours' most common label."""
    labels = allowed_labels()
    fixed = {}
    for field in LABEL_FIELDS:
        allowed = labels[field]
        if field == "subcategory" and fixed.get("category"):
            allowed = labels["subcategories_by_category"][fixed["category"]]
        fixed[field] = match_allowed(answer.get(field), allowed) or most_common_label(neighbours, field, allowed)
    return fixed


def confidence(labels: dict, neighbours: list[dict]) -> dict:
    """Takes the chosen labels and the neighbours.
    Returns, per field, the share of the five neighbours with the same label (0.0 to 1.0)."""
    return {
        field: round(sum(1 for n in neighbours if n.get(field) == labels[field]) / NEIGHBOUR_COUNT, 2)
        for field in LABEL_FIELDS
    }


def classify(text: str, neighbours: list[dict]) -> dict:
    """Takes the new ticket's text and its most similar past tickets (only the first five are used).
    Returns the four labels plus a confidence for each, in the team's agreed shape."""
    neighbours = neighbours[:NEIGHBOUR_COUNT]
    try:
        answer = ask_json(build_prompt(text, neighbours))
    except Exception as error:  # no key, network down, broken JSON twice: fall back to the neighbours
        logger.warning("LLM classification failed, using the neighbours' labels instead: %s", error)
        answer = {}
    labels = fix_labels(answer, neighbours)
    return {**labels, "confidence": confidence(labels, neighbours)}


if __name__ == "__main__":
    import json

    hand_picked = ["INC00216", "INC00227", "INC00271", "INC00211", "INC00219"]  # until search is ready
    tickets = {ticket["ticket_id"]: ticket for ticket in load_tickets()}
    new_ticket = "VPN keeps dropping in the hotel and SAP disconnects every few minutes. Call me on +91 9876543210."
    print(json.dumps(classify(new_ticket, [tickets[i] for i in hand_picked]), indent=2))
