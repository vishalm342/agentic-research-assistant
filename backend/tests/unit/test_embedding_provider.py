"""Regression tests for embedding request batching, timeout and diagnostics."""

import httpx
import pytest

from app.retrieval import embeddings
from app.retrieval.embeddings import EmbeddingError, OpenAICompatibleEmbeddingProvider

SECRET = "test-secret-key"


def provider(**kwargs):
    return OpenAICompatibleEmbeddingProvider(
        base_url="http://localhost:11434/v1",
        model="qwen3-embedding:4b",
        api_key=SECRET,
        dimensions=3,
        **kwargs,
    )


class FakeResponse:
    def __init__(self, count):
        self.count = count

    def raise_for_status(self):
        return None

    def json(self):
        return {"data": [{"embedding": [0.1, 0.2, 0.3]} for _ in range(self.count)]}


def test_large_inputs_are_split_into_batches_with_configured_timeout(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((len(json["input"]), timeout))
        return FakeResponse(len(json["input"]))

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    vectors = provider(batch_size=8, timeout=90)._embed(["chunk text"] * 20)

    assert len(vectors) == 20
    assert calls == [(8, 90), (8, 90), (4, 90)]


def test_read_timeout_reports_cause_without_secrets(monkeypatch, caplog):
    # Regression: one request for a whole run exceeded the fixed 60s timeout
    # on a local Ollama server, and the error hid that it was a ReadTimeout.
    def fake_post(url, headers, json, timeout):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    with pytest.raises(EmbeddingError) as caught:
        provider(batch_size=4, timeout=30)._embed(["chunk text"] * 3)

    message = str(caught.value)
    assert "ReadTimeout" in message
    assert "batch of 3 input(s)" in message
    assert "timeout 30s" in message
    assert isinstance(caught.value.__cause__, httpx.ReadTimeout)
    assert SECRET not in message
    assert SECRET not in caplog.text


def test_http_error_status_is_reported(monkeypatch):
    def fake_post(url, headers, json, timeout):
        request = httpx.Request("POST", url)
        response = httpx.Response(404, request=request, text="model not found")
        response.raise_for_status()

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    with pytest.raises(EmbeddingError, match="HTTPStatusError HTTP 404"):
        provider()._embed(["chunk text"])


def test_invalid_batch_size_is_rejected():
    with pytest.raises(EmbeddingError):
        provider(batch_size=0)
