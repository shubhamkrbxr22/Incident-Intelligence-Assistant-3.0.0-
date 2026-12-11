"""Tests for the vector cache in src/embeddings.py. The embedding API is faked."""
import numpy as np
import pytest

from src import embeddings


@pytest.fixture
def fake_embed(tmp_path, monkeypatch):
    """Points the cache at a temporary folder and replaces the API call.
    Returns the list of text batches the fake API was asked to embed."""
    monkeypatch.setattr(embeddings, "CACHE_FILE", tmp_path / "vectors.npy")
    monkeypatch.setattr(embeddings, "FINGERPRINT_FILE", tmp_path / "vectors.sha256")
    calls = []

    def embed(texts):
        calls.append(list(texts))
        return np.ones((len(texts), 3), dtype=np.float32)

    monkeypatch.setattr(embeddings, "embed", embed)
    return calls


def test_same_texts_use_the_cache(fake_embed):
    embeddings.embed_tickets(["a", "b"])
    embeddings.embed_tickets(["a", "b"])
    assert len(fake_embed) == 1


def test_changed_text_with_same_count_rebuilds(fake_embed):
    embeddings.embed_tickets(["mail neha.j@example.com", "b"])
    embeddings.embed_tickets(["mail [EMAIL]", "b"])
    assert len(fake_embed) == 2


def test_old_cache_without_fingerprint_is_rebuilt(fake_embed):
    np.save(embeddings.CACHE_FILE, np.zeros((2, 3), dtype=np.float32))  # a cache from before this change
    vectors = embeddings.embed_tickets(["a", "b"])
    assert len(fake_embed) == 1
    assert vectors.sum() == 6


def test_new_model_rebuilds(fake_embed, monkeypatch):
    embeddings.embed_tickets(["a", "b"])
    monkeypatch.setattr(embeddings, "EMBEDDING_MODEL", "another-model")
    embeddings.embed_tickets(["a", "b"])
    assert len(fake_embed) == 2
