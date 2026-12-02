"""Embedding provider contracts and an OpenAI-compatible implementation."""

from __future__ import annotations

import math
import os
from typing import Protocol

import httpx

from app.contracts import EvidenceChunk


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
    ) -> None:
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
        try:
            response = httpx.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": inputs},
                timeout=60,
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
            raise EmbeddingError(f"Embedding provider request failed: {exc}") from exc

    def embed_documents(self, chunks: list[EvidenceChunk]) -> list[list[float]]:
        return self._embed([chunk.text for chunk in chunks]) if chunks else []

    def embed_query(self, query: str) -> list[float]:
        vectors = self._embed([query])
        return vectors[0]
