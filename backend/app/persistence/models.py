"""Validated persistence documents for research sessions."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from app.contracts import (
    Citation,
    EvidenceChunk,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
    SourceRecord,
)

SessionStatus = Literal["created", "running", "completed", "failed"]


class ResearchSession(BaseModel):
    """JSON-safe session snapshot stored as one MongoDB document."""

    session_id: str = Field(min_length=1)
    request: ResearchRequest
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
    completion_metadata: dict[str, str | int | float | bool] = Field(
        default_factory=dict
    )

    def as_mongo(self) -> dict:
        """Serialize without leaking a driver-specific object into the model."""
        return self.model_dump(mode="json")
