"""Chroma-backed evidence index; source records remain citation authority."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from typing import Any, Protocol

from app.contracts import EvidenceChunk
from app.retrieval.embeddings import EmbeddingProvider, validate_vector
from app.workflow.progress import report

logger = logging.getLogger(__name__)

# chromadb 0.5.x calls posthog.capture() with an argument signature newer
# posthog releases reject, logging a harmless "Failed to send telemetry event"
# on every collection operation. Telemetry is disabled below; this keeps the
# leftover error line out of the logs. Only Chroma's telemetry logger is muted.
logging.getLogger("chromadb.telemetry.product.posthog").setLevel(logging.CRITICAL)


def _persistent_client(path: str):
    """Open a local Chroma store with anonymized telemetry disabled.

    Every client for the same path in this process must use identical
    settings, so all of Arbor's call sites go through this helper.
    """
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(
        path=path, settings=Settings(anonymized_telemetry=False)
    )


def content_hash(model_key: str, text: str) -> str:
    """Fingerprint of (embedding model, exact chunk text).

    The same text embedded by the same model yields the same vector, so a
    matching fingerprint lets a later run reuse the stored vector. Any change to
    the text or the model produces a different fingerprint.
    """
    return hashlib.sha256(f"{model_key}\x00{text}".encode()).hexdigest()


class EvidenceIndexError(RuntimeError):
    pass


def versioned_collection_name(
    base_name: str, provider: str, model: str, dimensions: int
) -> str:
    """Keep vectors from different embedding spaces in separate collections."""
    model_slug = re.sub(r"[^a-zA-Z0-9]+", "_", model).strip("_").lower()
    provider_slug = re.sub(r"[^a-zA-Z0-9]+", "_", provider).strip("_").lower()
    return f"{base_name}__{provider_slug}_{model_slug}__{dimensions}d"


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
        # Synthesizer and Critic query with the same text; embed it once.
        self._query_vectors: dict[str, list[float]] = {}
        if collection is not None:
            self.collection = collection
            return
        try:
            import chromadb  # noqa: F401 - availability check
        except ImportError as exc:
            raise EvidenceIndexError(
                "Chroma is not installed; install backend/requirements.txt"
            ) from exc
        try:
            client = _persistent_client(path)
            metadata = self._embedding_metadata()
            self.collection = client.get_or_create_collection(
                name=collection_name, metadata=metadata
            )
            self._validate_collection_metadata()
        except Exception as exc:
            raise EvidenceIndexError(f"Could not open Chroma store: {exc}") from exc

    def _embedding_metadata(self) -> dict[str, str | int]:
        return {
            "embedding_provider": str(
                getattr(self.embedding_provider, "provider", "custom")
            ),
            "embedding_model": str(
                getattr(
                    self.embedding_provider,
                    "model",
                    type(self.embedding_provider).__name__,
                )
            ),
            "embedding_dimensions": int(
                getattr(self.embedding_provider, "dimensions", 0) or 0
            ),
        }

    def _validate_collection_metadata(self) -> None:
        metadata = self.collection.metadata or {}
        expected = self._embedding_metadata()
        if any(metadata.get(key) != value for key, value in expected.items()):
            if self.collection.count() > 0:
                raise EvidenceIndexError(
                    "Chroma collection has missing or incompatible embedding metadata; "
                    "use a new embedding-versioned collection or migrate its "
                    "stored chunks"
                )
            self.collection.modify(metadata=expected)

    def _model_key(self) -> str:
        provider = self.embedding_provider
        name = getattr(provider, "model", None) or type(provider).__name__
        return (
            f"{getattr(provider, 'provider', 'custom')}|{name}|"
            f"{getattr(provider, 'dimensions', None)}"
        )

    def _cached_vectors(self, hashes: set[str]) -> dict[str, list[float]]:
        """Vectors already stored for these fingerprints (any run)."""
        if not hashes:
            return {}
        try:
            result = self.collection.get(
                where={"content_hash": {"$in": sorted(hashes)}},
                include=["embeddings", "metadatas"],
            )
        except Exception:
            # The cache is only an optimisation; fall back to embedding.
            logger.warning("Embedding cache lookup failed; embedding all chunks")
            return {}
        embeddings = result.get("embeddings")
        metadatas = result.get("metadatas")
        if embeddings is None or metadatas is None:
            return {}
        dimensions = getattr(self.embedding_provider, "dimensions", None)
        cached: dict[str, list[float]] = {}
        for vector, metadata in zip(embeddings, metadatas):
            key = (metadata or {}).get("content_hash")
            if not key or key in cached or vector is None:
                continue
            try:
                cached[key] = validate_vector(
                    [float(value) for value in vector], dimensions
                )
            except Exception:
                continue  # unusable stored vector: embed this chunk again
        return cached

    def upsert(self, chunks: list[EvidenceChunk]) -> None:
        if not chunks:
            return
        try:
            model_key = self._model_key()
            hashes = [content_hash(model_key, chunk.text) for chunk in chunks]
            cached = self._cached_vectors(set(hashes))
            missing = [c for c, h in zip(chunks, hashes) if h not in cached]
            reused = len(chunks) - len(missing)
            if reused:
                report("cache", reused=reused, total=len(chunks))
            fresh = self.embedding_provider.embed_documents(missing) if missing else []
            if len(fresh) != len(missing):
                raise EvidenceIndexError("Embedding count does not match chunk count")
            dimensions = getattr(self.embedding_provider, "dimensions", None)
            fresh = [validate_vector(vector, dimensions) for vector in fresh]
            new_vectors = iter(fresh)
            vectors = [cached[h] if h in cached else next(new_vectors) for h in hashes]
            self.collection.upsert(
                # Run-scoped ids: a later run indexing the same page never
                # overwrites another session's chunks.
                ids=[f"{chunk.run_id}:{chunk.evidence_id}" for chunk in chunks],
                embeddings=vectors,
                documents=[chunk.text for chunk in chunks],
                metadatas=[
                    {**self._metadata(chunk), "content_hash": h}
                    for chunk, h in zip(chunks, hashes)
                ],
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
            cache = self.__dict__.setdefault("_query_vectors", {})
            query_vector = cache.get(query)
            if query_vector is None:
                query_vector = validate_vector(
                    self.embedding_provider.embed_query(query),
                    getattr(self.embedding_provider, "dimensions", None),
                )
                cache[query] = query_vector
            result = self.collection.query(
                query_embeddings=[query_vector],
                n_results=limit,
                where={"run_id": run_id},
            )
            ids = (result.get("ids") or [[]])[0]
            documents = (result.get("documents") or [[]])[0]
            metadatas = (result.get("metadatas") or [[]])[0]
            chunks = []
            for chunk_id, document, metadata in zip(ids, documents, metadatas):
                fields = dict(metadata)
                fields.pop("content_hash", None)
                # Older rows used the bare evidence id as the Chroma id.
                evidence_id = fields.pop("evidence_id", chunk_id)
                chunks.append(
                    EvidenceChunk(evidence_id=evidence_id, text=document, **fields)
                )
            return chunks
        except Exception as exc:
            raise EvidenceIndexError(f"Could not query Chroma: {exc}") from exc

    def has_run(self, run_id: str) -> bool:
        """Whether any chunk of this run is indexed in this collection."""
        try:
            found = self.collection.get(where={"run_id": run_id}, limit=1, include=[])
        except Exception as exc:
            raise EvidenceIndexError(f"Could not query Chroma: {exc}") from exc
        return bool(found.get("ids"))

    @staticmethod
    def _metadata(chunk: EvidenceChunk) -> dict[str, str | int]:
        metadata: dict[str, str | int] = {
            "evidence_id": chunk.evidence_id,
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


def delete_run_evidence(path: str, collection_name: str, run_id: str) -> None:
    """Remove every indexed chunk of one research run (no embeddings needed)."""
    try:
        import chromadb  # noqa: F401 - availability check
    except ImportError as exc:
        raise EvidenceIndexError("Chroma is not installed") from exc
    try:
        client = _persistent_client(path)
        collection = client.get_or_create_collection(name=collection_name)
        collection.delete(where={"run_id": run_id})
    except Exception as exc:
        raise EvidenceIndexError(f"Could not delete run evidence: {exc}") from exc


class InMemoryEvidenceIndex(ChromaEvidenceIndex):
    """Deterministic local test adapter with cosine similarity and run filters."""

    def __init__(self, embedding_provider: EmbeddingProvider) -> None:
        self.embedding_provider = embedding_provider
        self._rows: dict[str, tuple[EvidenceChunk, list[float]]] = {}

    def upsert(self, chunks: list[EvidenceChunk]) -> None:
        vectors = self.embedding_provider.embed_documents(chunks)
        if len(vectors) != len(chunks):
            raise EvidenceIndexError("Embedding count does not match chunk count")
        dimensions = getattr(self.embedding_provider, "dimensions", None)
        for chunk, vector in zip(chunks, vectors):
            self._rows[f"{chunk.run_id}:{chunk.evidence_id}"] = (
                chunk,
                validate_vector(vector, dimensions),
            )

    def has_run(self, run_id: str) -> bool:
        return any(chunk.run_id == run_id for chunk, _ in self._rows.values())

    def query(self, query: str, run_id: str, limit: int = 8) -> list[EvidenceChunk]:
        query_vector = validate_vector(
            self.embedding_provider.embed_query(query),
            getattr(self.embedding_provider, "dimensions", None),
        )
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
