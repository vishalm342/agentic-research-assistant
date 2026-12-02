"""Structured-model boundary with an OpenAI-compatible HTTP adapter."""

import json
from typing import Protocol

from app.contracts import (
    CriticResult,
    EvidenceChunk,
    ResearchFinding,
    ResearchRequest,
)


class ConfigurationError(RuntimeError):
    pass


class StructuredResearchModel(Protocol):
    def synthesize(
        self, request: ResearchRequest, evidence: list[EvidenceChunk]
    ) -> list[ResearchFinding]: ...
    def critique(
        self,
        request: ResearchRequest,
        findings: list[ResearchFinding],
        evidence: list[EvidenceChunk],
    ) -> CriticResult: ...


class UnconfiguredModel:
    def synthesize(
        self, request: ResearchRequest, evidence: list[EvidenceChunk]
    ) -> list[ResearchFinding]:
        raise ConfigurationError(
            "Configure ARBOR_LLM_MODEL and ARBOR_LLM_API_KEY before running research"
        )

    def critique(
        self,
        request: ResearchRequest,
        findings: list[ResearchFinding],
        evidence: list[EvidenceChunk],
    ) -> CriticResult:
        raise ConfigurationError(
            "Configure ARBOR_LLM_MODEL and ARBOR_LLM_API_KEY before running research"
        )


class OpenAICompatibleModel:
    """Call a configured JSON-capable chat-completions endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
    ) -> None:
        # Defaults come from Settings, which reads both real environment
        # variables and the local .env file (os.getenv only sees the former).
        from app.core.config import settings

        self.base_url = (base_url or settings.llm_base_url).rstrip("/")
        self.api_key = api_key or settings.llm_api_key
        self.model = model or settings.llm_model
        if not self.api_key or not self.model:
            raise ConfigurationError(
                "Configure ARBOR_LLM_MODEL and ARBOR_LLM_API_KEY "
                "before running research"
            )

    def _call(self, system: str, payload: dict) -> dict:
        import httpx

        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload)},
                ],
            },
            timeout=60,
        )
        response.raise_for_status()
        return json.loads(response.json()["choices"][0]["message"]["content"])

    def synthesize(
        self, request: ResearchRequest, evidence: list[EvidenceChunk]
    ) -> list[ResearchFinding]:
        data = self._call(
            "Return JSON with a findings array. Cite only supplied "
            "evidence_ids and source_ids.",
            {
                "topic": request.topic,
                "evidence": [item.model_dump() for item in evidence],
            },
        )
        return [
            ResearchFinding.model_validate(item) for item in data.get("findings", [])
        ]

    def critique(
        self,
        request: ResearchRequest,
        findings: list[ResearchFinding],
        evidence: list[EvidenceChunk],
    ) -> CriticResult:
        data = self._call(
            "Return one JSON critic object. Review evidence coverage and "
            "unsupported claims; do not claim factual proof.",
            {
                "topic": request.topic,
                "findings": [item.model_dump() for item in findings],
                "evidence": [item.model_dump() for item in evidence],
            },
        )
        return CriticResult.model_validate(data)
