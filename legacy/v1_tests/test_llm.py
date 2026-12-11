"""Tests for src/llm.py. The model is faked, so these run without an API key or internet."""
import pytest

from src import llm


def fake_model(replies: list[str]):
    """Takes the replies the fake model should give, in order.
    Returns a stand-in for call_model plus the list of prompts it received."""
    prompts = []

    def call(prompt: str) -> str:
        prompts.append(prompt)
        return replies[len(prompts) - 1]

    return call, prompts


def test_good_json_first_try(monkeypatch):
    call, prompts = fake_model(['{"ok": true}'])
    monkeypatch.setattr(llm, "call_model", call)
    assert llm.ask_json('Reply with {"ok": true}') == {"ok": True}
    assert len(prompts) == 1


def test_retries_once_when_json_is_broken(monkeypatch):
    call, prompts = fake_model(["not json", '{"ok": true}'])
    monkeypatch.setattr(llm, "call_model", call)
    assert llm.ask_json("anything") == {"ok": True}
    assert len(prompts) == 2


def test_raises_with_raw_reply_after_two_failures(monkeypatch):
    call, _ = fake_model(["broken", "still broken"])
    monkeypatch.setattr(llm, "call_model", call)
    with pytest.raises(ValueError, match="still broken"):
        llm.ask_json("anything")


def test_a_json_list_counts_as_broken(monkeypatch):
    call, prompts = fake_model(["[1, 2]", '{"ok": true}'])
    monkeypatch.setattr(llm, "call_model", call)
    assert llm.ask_json("anything") == {"ok": True}
    assert len(prompts) == 2


def test_missing_key_gives_clear_error(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY is missing"):
        llm.get_api_key()
