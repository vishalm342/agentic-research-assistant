"""Embedding provider contracts and an OpenAI-compatible implementation."""

from __future__ import annotations

import logging
import math
import time
from typing import Protocol

import httpx

from app.contracts import EvidenceChunk
from app.workflow.progress import report

logger = logging.getLogger(__name__)

# Low-tier Voyage accounts can enforce a very small RPM limit. A full 60-second
# wait on the final retry lets a request survive a rolling one-minute window.
_MAX_RATE_LIMIT_RETRIES = 6


class EmbeddingError(RuntimeError):
    pass


def validate_vector(vector: list[float], dimensions: int | None = None) -> list[float]:
    if not vector or any(not isinstance(value, (float, int)) for value in vector):
        raise EmbeddingError(
            "Embedding response must contain a non-empty numeric vector"
        )
    result = [float(value) for value in vector]
    if any(not math.isfinite(value) for value in result):
        raise EmbeddingError("Embedding vector contains a non-finite value")
    if dimensions is not None and len(result) != dimensions:
        raise EmbeddingError(
            f"Embedding dimension mismatch: expected {dimensions}, got {len(result)}"
        )
    return result


class EmbeddingProvider(Protocol):
    dimensions: int | None

    def embed_documents(self, chunks: list[EvidenceChunk]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...


class VoyageEmbeddingProvider:
    """Call Voyage's embeddings API using Arbor's existing HTTPX adapter."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        dimensions: int | None = None,
        timeout: float | None = None,
        batch_size: int | None = None,
    ) -> None:
        from app.core.config import VOYAGE_EMBEDDINGS_BASE_URL, settings

        self.provider = settings.embedding_provider
        self.base_url = (base_url or VOYAGE_EMBEDDINGS_BASE_URL).rstrip("/")
        self.model = model or settings.embedding_model
        self.api_key = settings.embedding_api_key if api_key is None else api_key
        self.dimensions = (
            settings.embedding_dimensions if dimensions is None else dimensions
        )
        self.timeout = (
            settings.embedding_timeout_seconds if timeout is None else timeout
        )
        self.batch_size = (
            settings.embedding_batch_size if batch_size is None else batch_size
        )
        if self.provider != "voyage":
            raise EmbeddingError("ARBOR_EMBEDDING_PROVIDER must be 'voyage'")
        if self.model != "voyage-4-lite":
            raise EmbeddingError("ARBOR_EMBEDDING_MODEL must be 'voyage-4-lite'")
        if self.dimensions != 1024:
            raise EmbeddingError("Voyage voyage-4-lite must use 1024 dimensions")
        if self.batch_size < 1 or self.timeout <= 0:
            raise EmbeddingError("Embedding batch size and timeout must be positive")
        if not self.model or not self.api_key:
            raise EmbeddingError(
                "Configure ARBOR_EMBEDDING_API_KEY for Voyage AI"
            )

    def embed_texts(
        self, inputs: list[str], input_type: str, progress: bool = False
    ) -> list[list[float]]:
        if input_type not in {"document", "query"}:
            raise EmbeddingError("Voyage input_type must be 'document' or 'query'")
        vectors: list[list[float]] = []
        for start in range(0, len(inputs), self.batch_size):
            vectors.extend(
                self._embed_batch(inputs[start : start + self.batch_size], input_type)
            )
            if progress:
                report("embed", done=len(vectors), total=len(inputs))
        return vectors

    def _embed_batch(self, inputs: list[str], input_type: str) -> list[list[float]]:
        try:
            for retry_index in range(_MAX_RATE_LIMIT_RETRIES + 1):
                try:
                    response = httpx.post(
                        f"{self.base_url}/embeddings",
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        json={
                            "model": self.model,
                            "input": inputs,
                            "input_type": input_type,
                            "output_dimension": self.dimensions,
                        },
                        timeout=self.timeout,
                    )
                    response.raise_for_status()
                    data = response.json().get("data", [])
                    vectors = [
                        validate_vector(item.get("embedding", []), self.dimensions)
                        for item in data
                    ]
                    if len(vectors) != len(inputs):
                        raise EmbeddingError(
                            "Embedding response count does not match input count"
                        )
                    return vectors
                except httpx.HTTPStatusError as exc:
                    if (
                        exc.response.status_code != 429
                        or retry_index >= _MAX_RATE_LIMIT_RETRIES
                    ):
                        raise
                    retry_after = exc.response.headers.get("Retry-After")
                    try:
                        delay = float(retry_after) if retry_after else 0
                    except ValueError:
                        delay = 0
                    if delay <= 0:
                        delay = min(2**retry_index, 60)
                    logger.warning(
                        "Voyage rate limit reached for a batch of %d %s input(s); "
                        "retrying after %.1f seconds (attempt %d/%d)",
                        len(inputs),
                        input_type,
                        delay,
                        retry_index + 1,
                        _MAX_RATE_LIMIT_RETRIES,
                    )
                    time.sleep(delay)
            raise AssertionError("Unreachable after Voyage retry loop")
        except EmbeddingError:
            raise
        except Exception as exc:
            # Safe diagnostics: exception type, status, batch size and timeout;
            # never the API key, request headers, or embedding vectors.
            detail = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                detail += f" HTTP {exc.response.status_code}"
            message = (
                f"Voyage embedding request failed ({detail}) for a batch of "
                f"{len(inputs)} {input_type} input(s), model {self.model!r}, "
                f"timeout {self.timeout:g}s"
            )
            logger.warning("%s", message)
            raise EmbeddingError(message) from exc

    def embed_documents(self, chunks: list[EvidenceChunk]) -> list[list[float]]:
        if not chunks:
            return []
        report("embed", done=0, total=len(chunks))
        return self.embed_texts(
            [chunk.text for chunk in chunks], "document", progress=True
        )

    def embed_query(self, query: str) -> list[float]:
        vectors = self.embed_texts([query], "query")
        return vectors[0]
