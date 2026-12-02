"""Embedding provider contracts and an OpenAI-compatible implementation."""

from __future__ import annotations

import logging
import math
import os
from typing import Protocol

import httpx

from app.contracts import EvidenceChunk

logger = logging.getLogger(__name__)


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


class OpenAICompatibleEmbeddingProvider:
    """Use a separately configured OpenAI-compatible embeddings endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        dimensions: int | None = None,
        timeout: float = 120.0,
        batch_size: int = 8,
    ) -> None:
        if batch_size < 1 or timeout <= 0:
            raise EmbeddingError("Embedding batch size and timeout must be positive")
        # Local servers (e.g. Ollama on CPU) embed a few chunks per second, so
        # a whole run in one request can exceed any fixed per-request timeout.
        self.timeout, self.batch_size = timeout, batch_size
        self.base_url = (
            base_url
            or os.getenv("ARBOR_EMBEDDING_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.model = model or os.getenv("ARBOR_EMBEDDING_MODEL")
        self.api_key = api_key or os.getenv("ARBOR_EMBEDDING_API_KEY")
        configured_dimensions = dimensions or os.getenv("ARBOR_EMBEDDING_DIMENSIONS")
        self.dimensions = int(configured_dimensions) if configured_dimensions else None
        if not self.model or not self.api_key:
            raise EmbeddingError(
                "Configure ARBOR_EMBEDDING_MODEL and ARBOR_EMBEDDING_API_KEY"
            )

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(inputs), self.batch_size):
            vectors.extend(self._embed_batch(inputs[start : start + self.batch_size]))
        return vectors

    def _embed_batch(self, inputs: list[str]) -> list[list[float]]:
        try:
            response = httpx.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": inputs},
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
        except EmbeddingError:
            raise
        except Exception as exc:
            # Safe diagnostics: exception type, status, batch size and timeout;
            # never the API key, request headers, or embedding vectors.
            detail = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                detail += f" HTTP {exc.response.status_code}"
            message = (
                f"Embedding provider request failed ({detail}) for a batch of "
                f"{len(inputs)} input(s), model {self.model!r}, "
                f"timeout {self.timeout:g}s"
            )
            logger.warning("%s: %s", message, exc)
            raise EmbeddingError(f"{message}: {exc}") from exc

    def embed_documents(self, chunks: list[EvidenceChunk]) -> list[list[float]]:
        return self._embed([chunk.text for chunk in chunks]) if chunks else []

    def embed_query(self, query: str) -> list[float]:
        vectors = self._embed([query])
        return vectors[0]
