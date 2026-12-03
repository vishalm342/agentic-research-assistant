from app.contracts import EvidenceChunk
from app.retrieval.chroma import (
    ChromaEvidenceIndex,
    EvidenceIndexError,
    InMemoryEvidenceIndex,
    versioned_collection_name,
)
from app.retrieval.embeddings import (
    EmbeddingError,
    VoyageEmbeddingProvider,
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
    from app.core.config import settings

    monkeypatch.delenv("ARBOR_EMBEDDING_MODEL", raising=False)
    monkeypatch.setattr(settings, "embedding_api_key", None)
    try:
        VoyageEmbeddingProvider()
    except EmbeddingError as exc:
        assert "ARBOR_EMBEDDING_API_KEY" in str(exc)
    else:
        raise AssertionError("unconfigured embedding provider was accepted")


def test_in_memory_index_filters_run_and_upsert_is_idempotent():
    index = InMemoryEvidenceIndex(FakeEmbeddings())
    index.upsert([chunk(), chunk("e2", "other-run")])
    index.upsert([chunk()])
    assert [item.evidence_id for item in index.query("topic", "run-1")] == ["e1"]
    assert index.query("topic", "missing") == []


class FakeCollection:
    """Minimal Chroma collection: upsert, metadata-filtered get, run query."""

    def __init__(self):
        self.rows = {}  # id -> (document, metadata, embedding)

    def upsert(self, ids, embeddings, documents, metadatas):
        for key, emb, doc, meta in zip(ids, embeddings, documents, metadatas):
            self.rows[key] = (doc, meta, emb)

    def get(self, where, include):
        wanted = set(where["content_hash"]["$in"])
        rows = [v for v in self.rows.values() if v[1].get("content_hash") in wanted]
        return {
            "embeddings": [v[2] for v in rows],
            "metadatas": [v[1] for v in rows],
        }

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


class CountingEmbeddings(FakeEmbeddings):
    def __init__(self, model="test-embed"):
        self.model = model
        self.embedded = []

    def embed_documents(self, chunks):
        self.embedded.extend(chunk.text for chunk in chunks)
        return super().embed_documents(chunks)


def test_chroma_adapter_upserts_metadata_and_queries_normalized_chunks():
    collection = FakeCollection()
    index = ChromaEvidenceIndex(FakeEmbeddings(), collection=collection)
    index.upsert([chunk()])
    index.upsert([chunk()])
    result = index.query("topic", "run-1")
    assert len(collection.rows) == 1
    assert result[0].source_id == "s1"
    assert str(result[0].source_url) == "https://example.com/a"


def test_chroma_rejects_wrong_document_and_query_dimensions():
    class WrongDimensions(FakeEmbeddings):
        def embed_documents(self, chunks):
            return [[1.0, 0.0, 0.0] for _ in chunks]

        def embed_query(self, query):
            return [1.0, 0.0, 0.0]

    index = ChromaEvidenceIndex(WrongDimensions(), collection=FakeCollection())
    try:
        index.upsert([chunk()])
    except EvidenceIndexError as exc:
        assert "dimension mismatch" in str(exc)
    else:
        raise AssertionError("wrong document vector dimension was accepted")

    try:
        index.query("query", "run-1")
    except EvidenceIndexError as exc:
        assert "dimension mismatch" in str(exc)
    else:
        raise AssertionError("wrong query vector dimension was accepted")


def test_embedding_versions_get_separate_chroma_collections():
    provider = type(
        "Provider",
        (),
        {"provider": "voyage", "model": "voyage-4-lite", "dimensions": 1024},
    )()
    assert versioned_collection_name(
        "arbor_evidence", provider.provider, provider.model, provider.dimensions
    ) == "arbor_evidence__voyage_voyage_4_lite__1024d"


def test_persistent_chroma_metadata_and_dimension_conflict_are_safe(tmp_path):
    index = ChromaEvidenceIndex(
        FakeEmbeddings(), path=str(tmp_path), collection_name="test_embeddings"
    )
    index.upsert([chunk()])
    assert index.collection.metadata == {
        "embedding_provider": "custom",
        "embedding_model": "FakeEmbeddings",
        "embedding_dimensions": 2,
    }
    assert [item.evidence_id for item in index.query("topic", "run-1")] == ["e1"]

    class NewEmbeddingSpace(FakeEmbeddings):
        dimensions = 3
        model = "new-model"

    try:
        ChromaEvidenceIndex(
            NewEmbeddingSpace(),
            path=str(tmp_path),
            collection_name="test_embeddings",
        )
    except EvidenceIndexError as exc:
        assert "incompatible embedding metadata" in str(exc)
    else:
        raise AssertionError("incompatible Chroma vector space was accepted")


def test_new_run_reuses_embeddings_for_identical_chunks_without_overwriting():
    collection = FakeCollection()
    provider = CountingEmbeddings()
    index = ChromaEvidenceIndex(provider, collection=collection)
    index.upsert([chunk("e1", "run-1")])
    index.upsert([chunk("e1", "run-2")])  # same page, same text, new run

    assert len(provider.embedded) == 1  # second run embedded nothing
    assert set(collection.rows) == {"run-1:e1", "run-2:e1"}  # both runs kept
    assert [c.evidence_id for c in index.query("q", "run-1")] == ["e1"]
    assert [c.evidence_id for c in index.query("q", "run-2")] == ["e1"]


def test_changed_text_or_model_is_embedded_again():
    collection = FakeCollection()
    provider = CountingEmbeddings()
    ChromaEvidenceIndex(provider, collection=collection).upsert([chunk("e1", "r1")])

    changed = chunk("e1", "r2").model_copy(
        update={"text": "The page changed since the last run, so re-embed it."}
    )
    ChromaEvidenceIndex(provider, collection=collection).upsert([changed])
    assert len(provider.embedded) == 2

    other_model = CountingEmbeddings(model="another-model")
    ChromaEvidenceIndex(other_model, collection=collection).upsert([chunk("e1", "r3")])
    assert len(other_model.embedded) == 1  # never reuses another model's vectors


def test_query_reads_rows_indexed_before_run_scoped_ids():
    collection = FakeCollection()
    legacy = chunk("s1:chunk:0")
    collection.rows["s1:chunk:0"] = (
        legacy.text,
        ChromaEvidenceIndex._metadata(legacy) | {"evidence_id": "s1:chunk:0"},
        [1.0, 0.0],
    )
    del collection.rows["s1:chunk:0"][1]["evidence_id"]
    result = ChromaEvidenceIndex(FakeEmbeddings(), collection=collection).query(
        "q", "run-1"
    )
    assert result[0].evidence_id == "s1:chunk:0"
