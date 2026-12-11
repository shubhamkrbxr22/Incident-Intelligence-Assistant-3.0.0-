"""Tests for src/masking.py, including every ticket in the real data."""
import csv
from pathlib import Path

import pytest

from src.masking import mask

TICKETS_FILE = Path(__file__).resolve().parent.parent / "data" / "tickets_all.csv"


def load_tickets() -> list[dict]:
    """Takes nothing; reads the ticket CSV.
    Returns one dict per ticket."""
    with open(TICKETS_FILE, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def ticket_text(ticket: dict) -> str:
    """Takes one ticket.
    Returns its title and description joined, the text that goes to the LLM."""
    return ticket["title"] + " " + ticket["description"]


def test_ticket_INC00072_has_no_email_after_masking():
    ticket = next(t for t in load_tickets() if t["ticket_id"] == "INC00072")
    assert "@" in ticket_text(ticket)
    masked = mask(ticket_text(ticket))
    assert "@" not in masked
    assert "[EMAIL]" in masked


def test_no_ticket_leaks_an_email_phone_or_employee_id():
    for ticket in load_tickets():
        masked = mask(ticket_text(ticket))
        assert "@example.com" not in masked, ticket["ticket_id"]
        assert "90000-" not in masked, ticket["ticket_id"]
        assert "EMP-" not in masked, ticket["ticket_id"]


@pytest.mark.parametrize("phone", ["9876543210", "98765 43210", "987-654-3210", "+91-90000-00011", "+91 9876543210"])
def test_phone_formats_are_masked(phone):
    assert mask(f"call me on {phone} today") == "call me on [PHONE] today"


@pytest.mark.parametrize("employee_id", ["EMP-0192", "EMP0192", "emp-0192"])
def test_employee_id_formats_are_masked(employee_id):
    assert mask(f"my ID is {employee_id}.") == "my ID is [EMP_ID]."


@pytest.mark.parametrize("safe_text", [
    "INC00072",
    "since 2026-09-25 17:08",
    "error 0x80070005",
    "port 443 and VLAN 1200",
    "build 22631.4602",
])
def test_ticket_ids_dates_and_codes_are_not_touched(safe_text):
    assert mask(safe_text) == safe_text


def test_empty_and_missing_text():
    assert mask("") == ""
    assert mask(None) == ""
