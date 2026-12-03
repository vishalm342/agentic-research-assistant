"""Live Voyage + temporary Chroma integration check; never uses research data."""

from __future__ import annotations

import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.contracts import EvidenceChunk  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.retrieval.chroma import (  # noqa: E402
    ChromaEvidenceIndex,
    versioned_collection_name,
)
from app.retrieval.embeddings import (  # noqa: E402
    EmbeddingError,
    VoyageEmbeddingProvider,
)


def main() -> int:
    if not settings.embedding_api_key:
        raise EmbeddingError("ARBOR_EMBEDDING_API_KEY is not configured")
    provider = VoyageEmbeddingProvider()
    document = "Voyage embeddings let Arbor search indexed research passages."
    query = "Find the passage about Voyage embeddings and Arbor search."
    chunk = EvidenceChunk(
        evidence_id="expected",
        source_id="smoke-source",
        source_url="https://example.com/voyage-smoke",
        source_title="Voyage smoke test",
        chunk_index=0,
        run_id="voyage-smoke",
        text=document,
    )
    document_vector = provider.embed_documents([chunk])[0]
    query_vector = provider.embed_query(query)
    if len(document_vector) != 1024 or len(query_vector) != 1024:
        raise EmbeddingError(
            "Voyage integration returned a vector outside 1024 dimensions"
        )

    import chromadb

    collection_name = f"voyage_smoke_{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory(prefix="arbor-voyage-smoke-") as temporary_path:
        client = chromadb.PersistentClient(path=temporary_path)
        metadata = {
            "embedding_provider": provider.provider,
            "embedding_model": provider.model,
            "embedding_dimensions": provider.dimensions,
        }
        collection = client.get_or_create_collection(
            name=collection_name, metadata=metadata
        )
        index = ChromaEvidenceIndex(
            provider,
            path=temporary_path,
            collection_name=collection_name,
            collection=collection,
        )
        index.collection.upsert(
            ids=["voyage-smoke:expected"],
            embeddings=[document_vector],
            documents=[document],
            metadatas=[
                {
                    "evidence_id": "expected",
                    "source_id": "smoke-source",
                    "source_url": "https://example.com/voyage-smoke",
                    "source_title": "Voyage smoke test",
                    "chunk_index": 0,
                    "run_id": "voyage-smoke",
                }
            ],
        )
        results = index.collection.query(
            query_embeddings=[query_vector],
            n_results=1,
            where={"run_id": "voyage-smoke"},
        )
        retrieved = (results.get("documents") or [[]])[0]
        if not retrieved or retrieved[0] != document:
            raise RuntimeError(
                "Temporary Chroma similarity search missed the test document"
            )
        client.delete_collection(name=collection_name)

    active_name = versioned_collection_name(
        settings.chroma_collection,
        settings.embedding_provider,
        settings.embedding_model,
        settings.embedding_dimensions,
    )
    print("Voyage API key configured: yes (value not displayed)")
    print(f"Provider/model: {provider.provider}/{provider.model}")
    print(
        f"Document/query vector dimensions: "
        f"{len(document_vector)}/{len(query_vector)}"
    )
    print("Temporary Chroma similarity search retrieved expected document: yes")
    print(f"Active collection name: {active_name}")
    print("Temporary Chroma collection removed: yes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
