"""Load the ticket data and the list of allowed labels.

Run from the project root to check it:  python -m src.data
"""
import csv
from pathlib import Path

TICKETS_FILE = Path(__file__).resolve().parent.parent / "data" / "tickets_all.csv"


def load_tickets() -> list[dict]:
    """Read every ticket from the CSV file.
    Returns a list of dicts, one per ticket; is_restricted becomes True or False."""
    with open(TICKETS_FILE, encoding="utf-8", newline="") as file:
        tickets = list(csv.DictReader(file))
    for ticket in tickets:
        ticket["is_restricted"] = ticket["is_restricted"] == "True"
    return tickets


def indexable(tickets: list[dict]) -> list[dict]:
    """Take all tickets.
    Returns only the ones that may be searched and shown (not restricted)."""
    return [ticket for ticket in tickets if not ticket["is_restricted"]]


def taxonomy(tickets: list[dict]) -> dict:
    """Take all tickets.
    Returns the allowed values for each label and each filter, sorted."""
    def values(field: str) -> list[str]:
        return sorted({ticket[field] for ticket in tickets})

    subcategories_by_category = {}
    for category in values("category"):
        matching = [t for t in tickets if t["category"] == category]
        subcategories_by_category[category] = sorted({t["subcategory"] for t in matching})

    return {
        "categories": values("category"),
        "subcategories": values("subcategory"),
        "subcategories_by_category": subcategories_by_category,
        "priorities": values("priority"),
        "assignment_groups": values("assignment_group"),
        "applications": values("application"),
        "environments": values("environment"),
        "statuses": values("status"),
    }


if __name__ == "__main__":
    all_tickets = load_tickets()
    searchable = indexable(all_tickets)
    labels = taxonomy(all_tickets)

    print("Tickets loaded:      ", len(all_tickets))
    print("Tickets indexable:   ", len(searchable))
    print("Restricted (hidden): ", len(all_tickets) - len(searchable))
    for name, allowed in labels.items():
        if name != "subcategories_by_category":
            print(f"{name}: {allowed}")
