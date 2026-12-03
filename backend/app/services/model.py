"""Structured-model boundary with an OpenAI-compatible HTTP adapter."""

import json
import logging
from typing import Protocol

from pydantic import ValidationError

from app.contracts import (
    CriticResult,
    EvidenceChunk,
    ResearchFinding,
    ResearchRequest,
)

logger = logging.getLogger(__name__)

# Hosted free tiers (e.g. Groq) enforce small tokens-per-minute limits, and a
# deep run sends several large prompts in quick succession. Back off on 429,
# honouring Retry-After, within a bounded total wait that a Stop interrupts.
_MAX_RATE_LIMIT_RETRIES = 5
_MAX_RETRY_AFTER_SECONDS = 60.0
_MAX_RATE_LIMIT_WAIT_SECONDS = 90.0


class ConfigurationError(RuntimeError):
    pass


class ModelRateLimitError(RuntimeError):
    """The LLM provider kept rate-limiting; the message is user-safe."""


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


def _retry_after_seconds(value: str | None) -> float:
    try:
        return float(value) if value else 0.0
    except ValueError:
        return 0.0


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

    def _call(self, system: str, payload: dict, repair: str | None = None) -> dict:
        import httpx

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload)},
        ]
        if repair:
            messages.append({"role": "user", "content": repair})
        from app.workflow import progress

        waited = 0.0
        for retry_index in range(_MAX_RATE_LIMIT_RETRIES + 1):
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": messages,
                },
                timeout=60,
            )
            if getattr(response, "status_code", None) != 429:
                break
            delay = _retry_after_seconds(response.headers.get("Retry-After"))
            if delay <= 0:
                delay = min(2 ** (retry_index + 1), 30)
            delay = min(delay, _MAX_RETRY_AFTER_SECONDS)
            if (
                retry_index >= _MAX_RATE_LIMIT_RETRIES
                or waited + delay > _MAX_RATE_LIMIT_WAIT_SECONDS
            ):
                raise ModelRateLimitError(
                    f"The language model provider ({self.model}) is rate limiting "
                    f"requests (HTTP 429) after {waited:g}s of retries. Check the "
                    "provider's rate limits (tokens per minute) in its dashboard, "
                    "wait a minute and retry, or use a shallower depth."
                )
            logger.warning(
                "LLM rate limit reached; retrying after %.1f seconds (attempt %d/%d)",
                delay,
                retry_index + 1,
                _MAX_RATE_LIMIT_RETRIES,
            )
            waited += delay
            progress.sleep(delay)
        response.raise_for_status()
        return json.loads(response.json()["choices"][0]["message"]["content"])

    def _structured(self, system: str, payload: dict, parse):
        """Call the model and validate; on invalid output retry once with the
        validation errors (bounded repair), then fail clearly."""
        data = self._call(system, payload)
        try:
            return parse(data)
        except (ValidationError, TypeError, ValueError) as exc:
            repair = (
                "Your previous reply did not match the required JSON schema: "
                f"{str(exc)[:1500]}\nReply again with ONLY a JSON object that "
                "follows the schema exactly."
            )
            return parse(self._call(system, payload, repair))

    def synthesize(
        self, request: ResearchRequest, evidence: list[EvidenceChunk]
    ) -> list[ResearchFinding]:
        def parse(data: dict) -> list[ResearchFinding]:
            items = data.get("findings")
            if not isinstance(items, list):
                raise ValueError("'findings' must be a JSON array")
            return [ResearchFinding.model_validate(item) for item in items]

        return self._structured(
            SYNTHESIZER_PROMPT,
            {
                "topic": request.topic,
                "depth": request.depth,
                "aspects_to_cover": request.constraints.aspects,
                "source_preferences": request.constraints.sources,
                "evidence": _evidence_payload(evidence),
            },
            parse,
        )

    def critique(
        self,
        request: ResearchRequest,
        findings: list[ResearchFinding],
        evidence: list[EvidenceChunk],
    ) -> CriticResult:
        return self._structured(
            CRITIC_PROMPT,
            {
                "topic": request.topic,
                "depth": request.depth,
                "aspects_to_cover": request.constraints.aspects,
                "max_refinements": request.max_refinements,
                "findings": [item.model_dump(mode="json") for item in findings],
                "evidence": _evidence_payload(evidence),
            },
            CriticResult.model_validate,
        )


def _evidence_payload(evidence: list[EvidenceChunk]) -> list[dict]:
    # Only what the model needs to cite; URLs stay server-side as provenance.
    return [
        {
            "evidence_id": item.evidence_id,
            "source_id": item.source_id,
            "source_title": item.source_title,
            "text": item.text,
        }
        for item in evidence
    ]


SYNTHESIZER_PROMPT = """You are the Synthesizer in a research pipeline.
Using ONLY the supplied evidence passages, write atomic, self-contained findings
that answer the topic and explicitly cover each requested aspect when evidence
allows. Do not use outside knowledge. Source preferences are unverified query
hints; do not assert source authority based only on the hint.

Respond with ONE JSON object with exactly this shape and these key names:
{"findings": [
  {"finding_id": "f1",
   "claim": "One complete sentence stating the finding (10-1000 characters).",
   "evidence_ids": ["<evidence_id copied exactly from the input>"],
   "source_ids": ["<source_id of the cited passages>"],
   "relevance_score": 0.0,
   "confidence_score": 0.0}
]}

Rules:
- Return 3 to 8 findings when the evidence allows; return {"findings": []} if
  the evidence does not support any claim.
- finding_id values are "f1", "f2", ... in order.
- Every evidence_ids entry must be copied exactly from the input evidence, and
  every source_ids entry must be the source_id of a cited passage.
- relevance_score (how directly it answers the topic) and confidence_score (how
  strongly the cited passages support it) are numbers from 0 to 1.
- Use no other keys."""

CRITIC_PROMPT = """You are the Critic in a research pipeline. Review whether the
findings are supported by the supplied evidence and cover the topic and each
requested aspect. When requesting revision, make missing_aspects or issues
specific enough to guide a focused additional search. Do not
claim factual proof beyond the evidence.

Respond with ONE JSON object with exactly these keys:
{"decision": "accept" or "revise",
 "evidence_coverage": 0.0,
 "source_quality": 0.0,
 "unsupported_claims": ["finding_id or short description"],
 "missing_aspects": ["aspect of the topic not covered"],
 "issues": ["other problems"]}

Rules:
- evidence_coverage and source_quality are numbers from 0 to 1.
- Use "revise" only when more research would materially improve the findings.
- The three list fields are arrays of strings (empty arrays when none).
- Use no other keys."""
