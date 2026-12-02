from app.contracts import EvidenceChunk
from app.retrieval.chroma import ChromaEvidenceIndex, InMemoryEvidenceIndex
from app.retrieval.embeddings import (
    EmbeddingError,
    OpenAICompatibleEmbeddingProvider,
    validate_vector,
)


def chunk(evidence_id="e1", run_id="run-1"):
    return EvidenceChunk(
        evidence_id=evidence_id,
        source_id="s1",
        source_url="https://example.com/a",
        source_title="Example",
        chunk_index=0,
        run_id=run_id,
        text="This is sufficiently long evidence for vector retrieval tests.",
    )


class FakeEmbeddings:
    dimensions = 2

    def embed_documents(self, chunks):
        return [[1.0, 0.0] for _ in chunks]

    def embed_query(self, query):
        return [1.0, 0.0]


def test_embedding_validation_rejects_dimension_mismatch():
    try:
        validate_vector([1.0, 2.0], dimensions=3)
    except EmbeddingError as exc:
        assert "dimension mismatch" in str(exc)
    else:
        raise AssertionError("dimension mismatch was accepted")


def test_embedding_provider_requires_explicit_configuration(monkeypatch):
    monkeypatch.delenv("ARBOR_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("ARBOR_EMBEDDING_API_KEY", raising=False)
    try:
        OpenAICompatibleEmbeddingProvider()
    except EmbeddingError as exc:
        assert "ARBOR_EMBEDDING_MODEL" in str(exc)
    else:
        raise AssertionError("unconfigured embedding provider was accepted")


def test_in_memory_index_filters_run_and_upsert_is_idempotent():
    index = InMemoryEvidenceIndex(FakeEmbeddings())
    index.upsert([chunk(), chunk("e2", "other-run")])
    index.upsert([chunk()])
    assert [item.evidence_id for item in index.query("topic", "run-1")] == ["e1"]
    assert index.query("topic", "missing") == []


class FakeCollection:
    def __init__(self):
        self.rows = {}

    def upsert(self, ids, embeddings, documents, metadatas):
        self.rows.update(dict(zip(ids, zip(documents, metadatas))))

    def query(self, query_embeddings, n_results, where):
        rows = [
            (key, value)
            for key, value in self.rows.items()
            if value[1]["run_id"] == where["run_id"]
        ]
        return {
            "ids": [[key for key, _ in rows[:n_results]]],
            "documents": [[value[0] for _, value in rows[:n_results]]],
            "metadatas": [[value[1] for _, value in rows[:n_results]]],
        }


def test_chroma_adapter_upserts_metadata_and_queries_normalized_chunks():
    collection = FakeCollection()
    index = ChromaEvidenceIndex(FakeEmbeddings(), collection=collection)
    index.upsert([chunk()])
    index.upsert([chunk()])
    result = index.query("topic", "run-1")
    assert len(collection.rows) == 1
    assert result[0].source_id == "s1"
    assert str(result[0].source_url) == "https://example.com/a"
