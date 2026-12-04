"""Validated persistence documents for research sessions."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from app.contracts import (
    Citation,
    CriticResult,
    EvidenceChunk,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
    SourceRecord,
)

SessionStatus = Literal[
    "created", "running", "completed", "failed", "expanding", "cancelled"
]
ExpansionStatus = Literal["completed", "no_new_findings", "failed"]


class BranchExpansionRecord(BaseModel):
    """Audit record of one branch-expansion attempt on a session."""

    expansion_id: str = Field(min_length=1)
    node_id: str = Field(min_length=1)
    instructions: str | None = None
    status: ExpansionStatus
    started_at: datetime
    completed_at: datetime | None = None
    web_research: bool = False
    added_node_ids: list[str] = Field(default_factory=list)
    new_source_ids: list[str] = Field(default_factory=list)
    refinement_iterations: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class ResearchSession(BaseModel):
    """JSON-safe session snapshot stored as one MongoDB document."""

    session_id: str = Field(min_length=1)
    # Firebase UID of the owner. None only for sessions created before
    # authentication existed; those are visible to nobody until claimed.
    owner_uid: str | None = None
    request: ResearchRequest
    # Optional display name set by the user; the research topic stays unchanged.
    title: str | None = Field(default=None, max_length=200)
    status: SessionStatus = "created"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    completed_at: datetime | None = None
    sources: list[SourceRecord] = Field(default_factory=list)
    evidence: list[EvidenceChunk] = Field(default_factory=list)
    final_synthesis: list[ResearchFinding] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    tree: KnowledgeTree | None = None
    errors: list[str] = Field(default_factory=list)
    expansions: list[BranchExpansionRecord] = Field(default_factory=list)
    completion_metadata: dict[str, str | int | float | bool] = Field(
        default_factory=dict
    )
    research_metadata: dict[str, object] = Field(default_factory=dict)

    def as_mongo(self) -> dict:
        """Serialize without leaking a driver-specific object into the model."""
        return self.model_dump(mode="json")


class BranchExpansionResponse(BaseModel):
    """API response for ``POST /api/research/expand``."""

    session_id: str
    node_id: str
    status: ExpansionStatus | Literal["duplicate"]
    expansion: BranchExpansionRecord
    critic: CriticResult | None = None
    session: ResearchSession
