"""Chroma-backed evidence index; source records remain citation authority."""

from __future__ import annotations

import math
from typing import Any, Protocol

from app.contracts import EvidenceChunk
from app.retrieval.embeddings import EmbeddingProvider, validate_vector


class EvidenceIndexError(RuntimeError):
    pass


class EvidenceIndex(Protocol):
    def upsert(self, chunks: list[EvidenceChunk]) -> None: ...

    def query(self, query: str, run_id: str, limit: int = 8) -> list[EvidenceChunk]: ...


class ChromaEvidenceIndex:
    def __init__(
        self,
        embedding_provider: EmbeddingProvider,
        path: str = "./.data/chroma",
        collection_name: str = "arbor_evidence",
        collection: Any | None = None,
    ) -> None:
        self.embedding_provider = embedding_provider
        if collection is not None:
            self.collection = collection
            return
        try:
            import chromadb
        except ImportError as exc:
            raise EvidenceIndexError(
                "Chroma is not installed; install backend/requirements.txt"
            ) from exc
        try:
            client = chromadb.PersistentClient(path=path)
            self.collection = client.get_or_create_collection(name=collection_name)
        except Exception as exc:
            raise EvidenceIndexError(f"Could not open Chroma store: {exc}") from exc

    def upsert(self, chunks: list[EvidenceChunk]) -> None:
        if not chunks:
            return
        try:
            vectors = self.embedding_provider.embed_documents(chunks)
            if len(vectors) != len(chunks):
                raise EvidenceIndexError("Embedding count does not match chunk count")
            self.collection.upsert(
                ids=[chunk.evidence_id for chunk in chunks],
                embeddings=vectors,
                documents=[chunk.text for chunk in chunks],
                metadatas=[self._metadata(chunk) for chunk in chunks],
            )
        except EvidenceIndexError:
            raise
        except Exception as exc:
            raise EvidenceIndexError(
                f"Could not index evidence in Chroma: {exc}"
            ) from exc

    def query(self, query: str, run_id: str, limit: int = 8) -> list[EvidenceChunk]:
        if limit <= 0:
            return []
        try:
            query_vector = validate_vector(self.embedding_provider.embed_query(query))
            result = self.collection.query(
                query_embeddings=[query_vector],
                n_results=limit,
                where={"run_id": run_id},
            )
            ids = (result.get("ids") or [[]])[0]
            documents = (result.get("documents") or [[]])[0]
            metadatas = (result.get("metadatas") or [[]])[0]
            return [
                EvidenceChunk(
                    evidence_id=chunk_id,
                    text=document,
                    **metadata,
                )
                for chunk_id, document, metadata in zip(ids, documents, metadatas)
            ]
        except Exception as exc:
            raise EvidenceIndexError(f"Could not query Chroma: {exc}") from exc

    @staticmethod
    def _metadata(chunk: EvidenceChunk) -> dict[str, str | int]:
        metadata: dict[str, str | int] = {
            "source_id": chunk.source_id,
            "source_url": str(chunk.source_url),
            "source_title": chunk.source_title,
            "chunk_index": chunk.chunk_index,
            "run_id": chunk.run_id,
        }
        if chunk.branch_id:
            metadata["branch_id"] = chunk.branch_id
        if chunk.locator:
            metadata["locator"] = chunk.locator
        return metadata


class InMemoryEvidenceIndex(ChromaEvidenceIndex):
    """Deterministic local test adapter with cosine similarity and run filters."""

    def __init__(self, embedding_provider: EmbeddingProvider) -> None:
        self.embedding_provider = embedding_provider
        self._rows: dict[str, tuple[EvidenceChunk, list[float]]] = {}

    def upsert(self, chunks: list[EvidenceChunk]) -> None:
        vectors = self.embedding_provider.embed_documents(chunks)
        if len(vectors) != len(chunks):
            raise EvidenceIndexError("Embedding count does not match chunk count")
        for chunk, vector in zip(chunks, vectors):
            self._rows[chunk.evidence_id] = (chunk, validate_vector(vector))

    def query(self, query: str, run_id: str, limit: int = 8) -> list[EvidenceChunk]:
        query_vector = validate_vector(self.embedding_provider.embed_query(query))
        scored = []
        for chunk, vector in self._rows.values():
            if chunk.run_id != run_id:
                continue
            denominator = math.sqrt(sum(x * x for x in query_vector)) * math.sqrt(
                sum(x * x for x in vector)
            )
            score = (
                sum(a * b for a, b in zip(query_vector, vector)) / denominator
                if denominator
                else 0
            )
            scored.append((score, chunk))
        return [
            chunk
            for _, chunk in sorted(scored, key=lambda item: item[0], reverse=True)[
                :limit
            ]
        ]
