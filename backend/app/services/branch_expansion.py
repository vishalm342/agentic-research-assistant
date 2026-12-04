"""Session lifecycle for adaptive branch expansion.

Validates the session and node, takes a per-session lock through an atomic
status transition, runs the branch-mode graph, merges the result into the
persisted session, and restores the previous valid tree on any failure.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from uuid import uuid4

from app.contracts import BranchExpansionRequest, Citation, KnowledgeTree
from app.core.research_budget import budget_for_depth
from app.persistence.models import (
    BranchExpansionRecord,
    BranchExpansionResponse,
    ResearchSession,
)
from app.persistence.repository import PersistenceError, SessionRepository
from app.retrieval.chroma import EvidenceIndex, EvidenceIndexError
from app.retrieval.embeddings import EmbeddingError
from app.retrieval.service import Retriever
from app.services.model import ConfigurationError, StructuredResearchModel
from app.workflow.expansion import (
    NodeNotFound,
    build_branch_context,
    build_expansion_request,
    find_path,
    iter_nodes,
    normalize_text,
)
from app.workflow.graph import run_branch_expansion
from app.workflow.state import merge_evidence, merge_findings

logger = logging.getLogger(__name__)

Dependencies = tuple[Retriever, StructuredResearchModel, EvidenceIndex]


class BranchExpansionError(RuntimeError):
    """Expansion error with a client-safe message and HTTP status."""

    status_code = 500

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ExpansionSessionNotFound(BranchExpansionError):
    status_code = 404


class ExpansionNodeNotFound(BranchExpansionError):
    status_code = 404


class SessionNotExpandable(BranchExpansionError):
    status_code = 409


class ExpansionInProgress(BranchExpansionError):
    status_code = 409


class ExpansionPersistenceError(BranchExpansionError):
    status_code = 503


class ExpansionWorkflowError(BranchExpansionError):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def tree_citations(tree: KnowledgeTree) -> list[Citation]:
    return [citation for node in iter_nodes(tree.root) for citation in node.citations]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _find_duplicate(
    session: ResearchSession, request: BranchExpansionRequest
) -> BranchExpansionRecord | None:
    instructions = normalize_text(request.instructions or "")
    for record in reversed(session.expansions):
        if (
            record.status == "completed"
            and record.node_id == request.node_id
            and normalize_text(record.instructions or "") == instructions
        ):
            return record
    return None


def _apply_success(
    session: ResearchSession, state: dict, record: BranchExpansionRecord
) -> ResearchSession:
    """Return a copy of the session with the expansion merged in."""
    updated = session.model_copy(deep=True)
    added = set(record.added_node_ids)
    if added:
        known = {source.source_id for source in updated.sources}
        new_sources = [
            source
            for source in state.get("sources", [])
            if source.source_id not in known
        ]
        record.new_source_ids = [source.source_id for source in new_sources]
        updated.tree = state["tree"]
        updated.sources = [*updated.sources, *new_sources]
        updated.evidence = merge_evidence(updated.evidence, state.get("evidence", []))
        updated.final_synthesis = merge_findings(
            updated.final_synthesis,
            [
                finding
                for finding in state.get("findings", [])
                if f"node_{finding.finding_id}" in added
            ],
        )
        updated.citations = tree_citations(updated.tree)
    updated.expansions.append(record)
    updated.status = "completed"
    updated.updated_at = _now()
    updated.completion_metadata = {
        **updated.completion_metadata,
        "source_count": len(updated.sources),
        "evidence_count": len(updated.evidence),
        "finding_count": len(updated.final_synthesis),
        "expansion_count": len(updated.expansions),
    }
    return updated


def ensure_session_indexed(index, session: ResearchSession) -> None:
    """Rebuild a session's vectors from its saved passages if none exist.

    The vector store can be empty for a session (an ephemeral disk after a
    redeploy, or vectors only in a collection for an older embedding model).
    The passages saved in MongoDB are re-embedded with the index's current
    model; no research is rerun. Indexes without ``has_run`` are left alone.
    """
    has_run = getattr(index, "has_run", None)
    if has_run is None or not session.evidence or has_run(session.session_id):
        return
    logger.warning(
        "Rebuilding %d indexed passage(s) for session %s from saved evidence",
        len(session.evidence),
        session.session_id,
    )
    index.upsert(session.evidence)


async def _restore(repository: SessionRepository, session: ResearchSession) -> None:
    """Persist the previous valid session; at minimum, release the lock."""
    try:
        await repository.update(session)
    except PersistenceError:
        try:
            await repository.transition_status(
                session.session_id, "expanding", "completed"
            )
        except PersistenceError:
            return


async def expand_branch(
    request: BranchExpansionRequest,
    repository: SessionRepository,
    dependencies: Callable[[], Dependencies],
) -> BranchExpansionResponse:
    try:
        session = await repository.get(request.session_id)
    except PersistenceError as exc:
        raise ExpansionPersistenceError("MongoDB persistence is unavailable") from exc
    if session is None:
        raise ExpansionSessionNotFound("Research session not found")
    if session.status == "expanding":
        raise ExpansionInProgress("An expansion is already running for this session")
    if session.status != "completed" or session.tree is None:
        raise SessionNotExpandable(
            "Only completed research sessions with a knowledge tree can be expanded"
        )
    try:
        find_path(session.tree, request.node_id)
    except NodeNotFound as exc:
        raise ExpansionNodeNotFound("Node not found in the session tree") from exc

    duplicate = _find_duplicate(session, request)
    if duplicate is not None:
        return BranchExpansionResponse(
            session_id=session.session_id,
            node_id=request.node_id,
            status="duplicate",
            expansion=duplicate,
            session=session,
        )

    try:
        locked = await repository.transition_status(
            session.session_id, "completed", "expanding"
        )
    except PersistenceError as exc:
        raise ExpansionPersistenceError("MongoDB persistence is unavailable") from exc
    if not locked:
        raise ExpansionInProgress("An expansion is already running for this session")

    record = BranchExpansionRecord(
        expansion_id=str(uuid4()),
        node_id=request.node_id,
        instructions=request.instructions,
        status="failed",
        started_at=_now(),
    )
    try:
        focused = build_expansion_request(
            session.request,
            session.tree,
            request.node_id,
            request.instructions,
            min(
                request.max_refinements,
                budget_for_depth(session.request.depth).refinement_passes,
            ),
        )
        branch = build_branch_context(
            session.tree,
            request.node_id,
            session.sources,
            {item.source_id for item in session.evidence},
        )
        retriever, model, index = dependencies()
        await asyncio.to_thread(ensure_session_indexed, index, session)
        state = await asyncio.to_thread(
            run_branch_expansion,
            focused,
            branch,
            retriever,
            model,
            index,
            session.session_id,
        )
    except Exception as exc:
        logger.exception("Branch expansion of %s failed", request.session_id)
        if isinstance(exc, (ConfigurationError, EmbeddingError, EvidenceIndexError)):
            status_code, message = 503, str(exc)
        else:
            status_code, message = 502, "Branch expansion workflow failed"
        record.error = message
        record.completed_at = _now()
        failed = session.model_copy(deep=True)
        failed.expansions.append(record)
        failed.status = "completed"
        failed.updated_at = _now()
        await _restore(repository, failed)
        raise ExpansionWorkflowError(
            f"{message}; the previous knowledge tree was preserved", status_code
        ) from exc

    record.added_node_ids = list(state.get("added_node_ids", []))
    record.status = "completed" if record.added_node_ids else "no_new_findings"
    record.web_research = bool(state.get("branch_web_research"))
    record.refinement_iterations = state.get("refinement_iterations", 0)
    record.warnings = list(state.get("warnings", []))
    record.completed_at = _now()
    updated = _apply_success(session, state, record)
    try:
        await repository.update(updated)
    except PersistenceError as exc:
        await _restore(repository, session.model_copy(update={"status": "completed"}))
        raise ExpansionPersistenceError(
            "Branch expansion finished but could not be persisted; "
            "the previous knowledge tree was kept"
        ) from exc
    return BranchExpansionResponse(
        session_id=updated.session_id,
        node_id=request.node_id,
        status=record.status,
        expansion=record,
        critic=state.get("critic"),
        session=updated,
    )
