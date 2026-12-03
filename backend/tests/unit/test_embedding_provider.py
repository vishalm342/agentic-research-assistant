"""Voyage request configuration, batching, dimensions and safe errors."""

import httpx
import pytest

from app.contracts import EvidenceChunk
from app.core.config import VOYAGE_EMBEDDINGS_BASE_URL, Settings
from app.retrieval import embeddings
from app.retrieval.embeddings import (
    EmbeddingError,
    VoyageEmbeddingProvider,
)

SECRET = "test-secret-key"
DIMENSIONS = 1024
VOYAGE_URL = "https://api.voyageai.com/v1"


def provider(**kwargs):
    config = {
        "base_url": VOYAGE_URL,
        "model": "voyage-4-lite",
        "api_key": SECRET,
        "dimensions": DIMENSIONS,
    }
    config.update(kwargs)
    return VoyageEmbeddingProvider(**config)


def chunk(text="A short evidence passage for Voyage embedding tests."):
    return EvidenceChunk(
        evidence_id="e1",
        source_id="s1",
        source_url="https://example.com/a",
        source_title="Example",
        chunk_index=0,
        run_id="run-1",
        text=text,
    )


class FakeResponse:
    def __init__(self, count):
        self.count = count

    def raise_for_status(self):
        return None

    def json(self):
        vector = [0.1] * DIMENSIONS
        return {"data": [{"embedding": vector} for _ in range(self.count)]}


def test_voyage_settings_are_loaded_from_env_file(tmp_path, monkeypatch):
    for name in (
        "ARBOR_EMBEDDING_PROVIDER",
        "ARBOR_EMBEDDING_MODEL",
        "ARBOR_EMBEDDING_API_KEY",
        "VOYAGE_API_KEY",
        "ARBOR_EMBEDDING_DIMENSIONS",
    ):
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ARBOR_EMBEDDING_PROVIDER=voyage\n"
        "ARBOR_EMBEDDING_MODEL=voyage-4-lite\n"
        "ARBOR_EMBEDDING_API_KEY=test-placeholder\n"
        "ARBOR_EMBEDDING_DIMENSIONS=1024\n"
    )
    loaded = Settings(_env_file=env_file)
    assert loaded.embedding_provider == "voyage"
    assert loaded.embedding_model == "voyage-4-lite"
    assert loaded.embedding_api_key == "test-placeholder"
    assert loaded.embedding_dimensions == DIMENSIONS
    assert VOYAGE_EMBEDDINGS_BASE_URL == VOYAGE_URL


def test_document_batches_use_voyage_document_input_and_1024_dimensions(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, headers, json, timeout))
        return FakeResponse(len(json["input"]))

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    vectors = provider(batch_size=2, timeout=90).embed_documents([chunk()] * 5)

    assert [len(vector) for vector in vectors] == [DIMENSIONS] * 5
    assert [(call[0], len(call[2]["input"])) for call in calls] == [
        (f"{VOYAGE_URL}/embeddings", 2),
        (f"{VOYAGE_URL}/embeddings", 2),
        (f"{VOYAGE_URL}/embeddings", 1),
    ]
    assert all(call[1]["Authorization"] == f"Bearer {SECRET}" for call in calls)
    assert all(call[2]["model"] == "voyage-4-lite" for call in calls)
    assert all(call[2]["input_type"] == "document" for call in calls)
    assert all(call[2]["output_dimension"] == DIMENSIONS for call in calls)
    assert all(call[3] == 90 for call in calls)


def test_default_batch_size_uses_two_requests_for_50_passages(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append(json)
        return FakeResponse(len(json["input"]))

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    monkeypatch.delenv("ARBOR_EMBEDDING_BATCH_SIZE", raising=False)
    monkeypatch.delenv("EMBEDDING_BATCH_SIZE", raising=False)

    vectors = provider().embed_documents([chunk()] * 50)

    assert len(vectors) == 50
    assert [len(call["input"]) for call in calls] == [32, 18]


def test_document_batch_retries_voyage_429_after_three_batches(monkeypatch):
    calls = []
    delays = []

    def fake_post(url, headers, json, timeout):
        calls.append(json)
        if len(calls) == 4:
            request = httpx.Request("POST", url)
            response = httpx.Response(
                429, request=request, headers={"Retry-After": "17"}
            )
            response.raise_for_status()
        return FakeResponse(len(json["input"]))

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    monkeypatch.setattr(embeddings.progress.time, "sleep", delays.append)

    vectors = provider(batch_size=8).embed_documents([chunk()] * 33)

    assert len(vectors) == 33
    assert [len(call["input"]) for call in calls] == [8, 8, 8, 8, 8, 1]
    assert delays == [17.0]
    assert all(call["model"] == "voyage-4-lite" for call in calls)
    assert all(call["input_type"] == "document" for call in calls)


def test_query_embedding_uses_voyage_query_input(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append(json)
        return FakeResponse(1)

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    vector = provider().embed_query("Find the matching passage")

    assert len(vector) == DIMENSIONS
    assert calls[0]["input"] == ["Find the matching passage"]
    assert calls[0]["input_type"] == "query"
    assert calls[0]["output_dimension"] == DIMENSIONS


def test_wrong_vector_dimensions_are_rejected(monkeypatch):
    class WrongDimensions(FakeResponse):
        def json(self):
            return {"data": [{"embedding": [0.1] * 2560}]}

    monkeypatch.setattr(
        embeddings.httpx,
        "post",
        lambda *args, **kwargs: WrongDimensions(1),
    )
    with pytest.raises(EmbeddingError, match="expected 1024, got 2560"):
        provider().embed_query("query")


def test_missing_key_and_wrong_model_or_dimensions_are_rejected(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "embedding_api_key", None)
    with pytest.raises(EmbeddingError, match="ARBOR_EMBEDDING_API_KEY"):
        VoyageEmbeddingProvider()
    with pytest.raises(EmbeddingError, match="voyage-4-lite"):
        provider(model="unsupported-model")
    with pytest.raises(EmbeddingError, match="1024 dimensions"):
        provider(dimensions=2560)


def test_timeout_error_does_not_log_or_raise_credentials(monkeypatch, caplog):
    def fake_post(url, headers, json, timeout):
        raise httpx.ReadTimeout("request timed out")

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    with pytest.raises(EmbeddingError, match="ReadTimeout") as caught:
        provider().embed_query("query")

    assert SECRET not in str(caught.value)
    assert SECRET not in caplog.text
    assert isinstance(caught.value.__cause__, httpx.ReadTimeout)


def test_http_status_is_reported_without_response_body_or_credentials(
    monkeypatch, caplog
):
    def fake_post(url, headers, json, timeout):
        request = httpx.Request("POST", url)
        response = httpx.Response(
            401, request=request, text=f"unauthorized {SECRET}"
        )
        response.raise_for_status()

    monkeypatch.setattr(embeddings.httpx, "post", fake_post)
    with pytest.raises(EmbeddingError, match="HTTP 401") as caught:
        provider().embed_query("query")

    assert SECRET not in str(caught.value)
    assert SECRET not in caplog.text


def test_invalid_batch_size_and_input_type_are_rejected():
    with pytest.raises(EmbeddingError, match="must be positive"):
        provider(batch_size=0)
    with pytest.raises(EmbeddingError, match="input_type"):
        provider().embed_texts(["query"], "search")


def test_research_route_uses_voyage_collection_version(monkeypatch, tmp_path):
    from app.api.routes import research
    from app.core.config import settings

    monkeypatch.setattr(settings, "chroma_path", str(tmp_path))
    monkeypatch.setattr(settings, "embedding_api_key", SECRET)
    index = research._embedding_index()

    assert isinstance(index.embedding_provider, VoyageEmbeddingProvider)
    assert index.collection.name == "arbor_evidence__voyage_voyage_4_lite__1024d"
    assert index.collection.metadata == {
        "embedding_provider": "voyage",
        "embedding_model": "voyage-4-lite",
        "embedding_dimensions": 1024,
    }
