"""Validated application contracts for Arbor's research workflow."""

import re
from datetime import date, datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

Depth = Literal["shallow", "medium", "deep"]


class ResearchConstraints(BaseModel):
    """Optional limits that shape retrieval and synthesis."""

    domains: list[str] = Field(default_factory=list, max_length=20)
    sources: list[str] = Field(default_factory=list, max_length=20)
    start_date: date | None = None
    end_date: date | None = None
    aspects: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_scope(self) -> "ResearchConstraints":
        domain_pattern = re.compile(r"^(?:\*\.)?(?:[a-z0-9-]+\.)+[a-z]{2,}$", re.I)
        normalized = []
        for value in self.domains:
            domain = value.strip().lower().rstrip(".")
            if not domain_pattern.fullmatch(domain):
                raise ValueError(f"Invalid domain: {value}")
            normalized.append(domain)
        self.domains = list(dict.fromkeys(normalized))
        self.sources = list(
            dict.fromkeys(value.strip() for value in self.sources if value.strip())
        )
        self.aspects = list(
            dict.fromkeys(value.strip() for value in self.aspects if value.strip())
        )
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        return self


class ResearchRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=500)
    depth: Depth = "medium"
    constraints: ResearchConstraints = Field(default_factory=ResearchConstraints)
    max_refinements: int = Field(default=1, ge=0, le=3)

    @model_validator(mode="after")
    def validate_refinement_budget(self) -> "ResearchRequest":
        cap = {"shallow": 1, "medium": 2, "deep": 3}[self.depth]
        if self.max_refinements > cap:
            raise ValueError(
                f"{self.depth} depth supports at most {cap} refinement pass(es)"
            )
        return self


class SourceRecord(BaseModel):
    source_id: str = Field(min_length=1)
    url: HttpUrl
    title: str = Field(min_length=1, max_length=500)
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    snippet: str = ""
    content: str = ""
    metadata: dict[str, str] = Field(default_factory=dict)


class EvidenceChunk(BaseModel):
    evidence_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_url: HttpUrl
    source_title: str = Field(min_length=1, max_length=500)
    chunk_index: int = Field(ge=0)
    run_id: str = Field(min_length=1)
    branch_id: str | None = None
    text: str = Field(min_length=20, max_length=10000)
    locator: str | None = None


class ResearchFinding(BaseModel):
    finding_id: str = Field(min_length=1)
    claim: str = Field(min_length=10, max_length=1000)
    evidence_ids: list[str] = Field(min_length=1)
    source_ids: list[str] = Field(min_length=1)
    relevance_score: float = Field(ge=0, le=1)
    confidence_score: float = Field(ge=0, le=1)


class Citation(BaseModel):
    source_id: str
    url: HttpUrl
    title: str
    locator: str | None = None


class CriticResult(BaseModel):
    decision: Literal["accept", "revise"]
    evidence_coverage: float = Field(ge=0, le=1)
    source_quality: float = Field(ge=0, le=1)
    unsupported_claims: list[str] = Field(default_factory=list)
    missing_aspects: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class KnowledgeNode(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    node_id: str = Field(min_length=1)
    parent_id: str | None = None
    title: str = Field(min_length=1, max_length=300)
    insight: str = Field(min_length=1, max_length=2000)
    children: list["KnowledgeNode"] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    relevance_score: float = Field(ge=0, le=1)
    confidence_score: float = Field(ge=0, le=1)


class KnowledgeTree(BaseModel):
    topic: str = Field(min_length=1)
    root: KnowledgeNode

    @model_validator(mode="after")
    def root_is_root(self) -> "KnowledgeTree":
        if self.root.parent_id is not None:
            raise ValueError("knowledge tree root cannot have a parent")
        return self


class BranchExpansionRequest(BaseModel):
    """Ask for deeper research on one node of a persisted research session."""

    session_id: str = Field(min_length=1, max_length=200)
    node_id: str = Field(min_length=1, max_length=200)
    instructions: str | None = Field(default=None, min_length=3, max_length=300)
    max_refinements: int = Field(default=1, ge=0, le=3)


class ResearchResult(BaseModel):
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    request: ResearchRequest
    sources: list[SourceRecord] = Field(default_factory=list)
    evidence: list[EvidenceChunk] = Field(default_factory=list)
    findings: list[ResearchFinding] = Field(default_factory=list)
    critic: CriticResult
    tree: KnowledgeTree
    refinement_iterations: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)
    research_metadata: dict[str, object] = Field(default_factory=dict)
