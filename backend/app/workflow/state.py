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


def _dedupe_by_id(existing: list, incoming: list) -> list:
    merged = {
        item.source_id
        if hasattr(item, "source_id")
        else item.evidence_id
        if hasattr(item, "evidence_id")
        else item.finding_id: item
        for item in existing
    }
    for item in incoming:
        key = (
            item.source_id
            if hasattr(item, "source_id")
            else item.evidence_id
            if hasattr(item, "evidence_id")
            else item.finding_id
        )
        merged[key] = item
    return list(merged.values())


def merge_sources(
    existing: list[SourceRecord], incoming: list[SourceRecord]
) -> list[SourceRecord]:
    return _dedupe_by_id(existing, incoming)


def merge_evidence(
    existing: list[EvidenceChunk], incoming: list[EvidenceChunk]
) -> list[EvidenceChunk]:
    return _dedupe_by_id(existing, incoming)


def merge_findings(
    existing: list[ResearchFinding], incoming: list[ResearchFinding]
) -> list[ResearchFinding]:
    return _dedupe_by_id(existing, incoming)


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
    # Branch-expansion mode only (see app.workflow.expansion). `branch` is an
    # input set once by the caller; the other two are single-writer outputs.
    branch: Any
    branch_web_research: bool
    added_node_ids: list[str]
