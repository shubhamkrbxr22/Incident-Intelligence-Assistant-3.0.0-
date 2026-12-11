"""Tests for src/classifier.py. The LLM is faked, so these run without an API key."""
import pytest

from src import classifier
from src.data import load_tickets

HAND_PICKED = ["INC00216", "INC00227", "INC00271", "INC00211", "INC00219"]  # 5 VPN tickets
NEW_TICKET = "VPN keeps dropping in the hotel and SAP disconnects. Mail me at ravi.c@example.com"


@pytest.fixture
def neighbours() -> list[dict]:
    """Five hand-picked VPN tickets: all Network/VPN, priorities P2,P2,P2,P4,P3, one Desktop Support."""
    tickets = {ticket["ticket_id"]: ticket for ticket in load_tickets()}
    return [tickets[ticket_id] for ticket_id in HAND_PICKED]


def fake_llm(monkeypatch, answer):
    """Takes the answer the fake LLM should give (a dict, or an Exception to raise).
    Returns the list the prompts get recorded in."""
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(classifier, "ask_json", ask)
    return prompts


def test_returns_four_labels_and_four_confidences(monkeypatch, neighbours):
    fake_llm(monkeypatch, {"category": "Network", "subcategory": "VPN", "priority": "P2", "assignment_group": "Network Ops"})
    result = classifier.classify(NEW_TICKET, neighbours)
    assert result == {
        "category": "Network", "subcategory": "VPN", "priority": "P2", "assignment_group": "Network Ops",
        "confidence": {"category": 1.0, "subcategory": 1.0, "priority": 0.6, "assignment_group": 0.8},
    }


def test_invented_label_is_replaced_by_most_common_neighbour_label(monkeypatch, neighbours):
    fake_llm(monkeypatch, {"category": "Network", "subcategory": "VPN", "priority": "Urgent", "assignment_group": "VPN Team"})
    result = classifier.classify(NEW_TICKET, neighbours)
    assert result["priority"] == "P2"
    assert result["assignment_group"] == "Network Ops"


def test_label_case_and_spaces_are_forgiven(monkeypatch, neighbours):
    fake_llm(monkeypatch, {"category": " network ", "subcategory": "vpn", "priority": "p3", "assignment_group": "desktop support"})
    result = classifier.classify(NEW_TICKET, neighbours)
    assert (result["category"], result["subcategory"], result["priority"], result["assignment_group"]) == \
        ("Network", "VPN", "P3", "Desktop Support")
    assert result["confidence"]["assignment_group"] == 0.2


def test_subcategory_must_belong_to_category(monkeypatch, neighbours):
    # "Account locked" is a real subcategory, but it belongs to Access, not Network.
    fake_llm(monkeypatch, {"category": "Network", "subcategory": "Account locked", "priority": "P2", "assignment_group": "Network Ops"})
    assert classifier.classify(NEW_TICKET, neighbours)["subcategory"] == "VPN"


def test_llm_failure_falls_back_to_neighbours(monkeypatch, neighbours):
    fake_llm(monkeypatch, RuntimeError("OPENAI_API_KEY is missing"))
    result = classifier.classify(NEW_TICKET, neighbours)
    assert (result["category"], result["subcategory"], result["priority"], result["assignment_group"]) == \
        ("Network", "VPN", "P2", "Network Ops")


def test_prompt_is_masked_and_lists_allowed_labels(monkeypatch, neighbours):
    prompts = fake_llm(monkeypatch, {})
    classifier.classify(NEW_TICKET, neighbours)
    prompt = prompts[0]
    assert "@example.com" not in prompt and "[EMAIL]" in prompt
    for group in ["Network Ops", "Service Desk", "Identity and Access"]:
        assert group in prompt


def test_only_first_five_neighbours_are_used(monkeypatch, neighbours):
    extra = [dict(neighbours[0], priority="P1") for _ in range(10)]
    fake_llm(monkeypatch, {"category": "Network", "subcategory": "VPN", "priority": "P2", "assignment_group": "Network Ops"})
    result = classifier.classify(NEW_TICKET, neighbours + extra)
    assert result["confidence"]["priority"] == 0.6


def test_allowed_labels_come_from_the_data():
    labels = classifier.allowed_labels()
    assert (len(labels["category"]), len(labels["subcategory"]), len(labels["priority"]), len(labels["assignment_group"])) == (5, 15, 4, 6)
