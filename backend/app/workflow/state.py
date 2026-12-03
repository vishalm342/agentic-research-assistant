"""Typed shared state and reducers used by the LangGraph workflow."""

from typing import Annotated, Any, TypedDict

from app.contracts import (
    CriticResult,
    EvidenceChunk,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
    SourceRecord,
)


def _dedupe(existing: list, incoming: list, key) -> list:
    """Merge by stable ID; a later record with the same ID replaces the earlier."""
    merged = {key(item): item for item in existing}
    for item in incoming:
        merged[key(item)] = item
    return list(merged.values())


def merge_sources(
    existing: list[SourceRecord], incoming: list[SourceRecord]
) -> list[SourceRecord]:
    return _dedupe(existing, incoming, lambda item: item.source_id)


def merge_evidence(
    existing: list[EvidenceChunk], incoming: list[EvidenceChunk]
) -> list[EvidenceChunk]:
    # Keyed by evidence_id: several chunks share one source_id.
    return _dedupe(existing, incoming, lambda item: item.evidence_id)


def merge_findings(
    existing: list[ResearchFinding], incoming: list[ResearchFinding]
) -> list[ResearchFinding]:
    return _dedupe(existing, incoming, lambda item: item.finding_id)


def merge_warnings(existing: list[str], incoming: list[str]) -> list[str]:
    return list(dict.fromkeys([*existing, *incoming]))


class ResearchState(TypedDict, total=False):
    run_id: str
    request: ResearchRequest
    sources: Annotated[list[SourceRecord], merge_sources]
    evidence: Annotated[list[EvidenceChunk], merge_evidence]
    findings: Annotated[list[ResearchFinding], merge_findings]
    critic: CriticResult
    tree: KnowledgeTree
    warnings: Annotated[list[str], merge_warnings]
    refinement_iterations: int
    refinement_requested: bool
    refinement_focus: list[str]
    research_metadata: dict[str, Any]
    research_passes: int
    synthesis_passes: int
    critic_passes: int
    # Branch-expansion mode only (see app.workflow.expansion). `branch` is an
    # input set once by the caller; the other two are single-writer outputs.
    branch: Any
    branch_web_research: bool
    added_node_ids: list[str]
