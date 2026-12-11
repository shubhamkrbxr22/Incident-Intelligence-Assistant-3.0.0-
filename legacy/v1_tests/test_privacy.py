"""Nothing personal leaves the system: every text that would go to OpenAI is recorded and checked.

The embedding API and the LLM are faked, so these run without a key.
The past tickets used are the real ones whose descriptions hold an email, phone number or employee ID.
"""
import numpy as np
import pytest

from src import recommender, reranker, search
from src.data import load_tickets
from src.gate import SCORE_THRESHOLD
from src.masking import EMAIL_PATTERN, EMPLOYEE_ID_PATTERN, PHONE_PATTERN, mask

NEW_TICKET = "Outlook keeps crashing. Reach me at neha.j@example.com or +91-90000-00011, ID EMP-0192."


def personal_data_in(text: str) -> list[str]:
    """Takes a text that would be sent out.
    Returns every email, phone number or employee ID still in it (empty means safe)."""
    return [match.group() for pattern in (EMAIL_PATTERN, PHONE_PATTERN, EMPLOYEE_ID_PATTERN)
            for match in pattern.finditer(text)]


@pytest.fixture
def tickets_with_personal_data() -> list[dict]:
    """The real resolved tickets whose description holds personal data, as reranked strong candidates."""
    found = [dict(t, rerank_score=SCORE_THRESHOLD, cause_label="same cause") for t in load_tickets()
             if t["status"] == "Resolved" and mask(t["description"]) != t["description"]]
    assert len(found) >= 5, "the data should contain tickets with personal data"
    return found


@pytest.fixture
def sent_to_llm(monkeypatch) -> list[str]:
    """Replaces ask_json in the reranker and recommender with a recorder.
    Returns the list the prompts are recorded in."""
    prompts = []

    def ask_json(prompt):
        prompts.append(prompt)
        return {}

    monkeypatch.setattr(reranker, "ask_json", ask_json)
    monkeypatch.setattr(recommender, "ask_json", ask_json)
    return prompts


def test_search_sends_no_personal_data_to_the_embedding_api(monkeypatch):
    sent = []

    def record(texts):
        sent.extend(texts)
        vectors = np.random.default_rng(0).random((len(texts), 8), dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    monkeypatch.setattr(search, "embed_tickets", record)
    monkeypatch.setattr(search, "embed", record)
    monkeypatch.setattr(search, "_index", None)  # rebuild the index with the recorder

    search.search(NEW_TICKET, k=5)
    assert len(sent) > 800  # the indexed tickets plus the query
    leaks = {text: personal_data_in(text) for text in sent if personal_data_in(text)}
    assert leaks == {}


def test_reranker_prompt_has_no_personal_data(sent_to_llm, tickets_with_personal_data):
    reranker.rerank(NEW_TICKET, tickets_with_personal_data)
    assert len(sent_to_llm) == 1
    assert personal_data_in(sent_to_llm[0]) == []
    assert "[EMAIL]" in sent_to_llm[0]


def test_recommender_prompt_has_no_personal_data(sent_to_llm, tickets_with_personal_data):
    recommender.recommend(NEW_TICKET, "answered", tickets_with_personal_data)
    assert len(sent_to_llm) == 1
    assert personal_data_in(sent_to_llm[0]) == []


def test_the_check_itself_catches_personal_data():
    assert personal_data_in(NEW_TICKET) == ["neha.j@example.com", "+91-90000-00011", "EMP-0192"]
