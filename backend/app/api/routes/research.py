"""First real research API endpoint."""

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query

from app.contracts import (
    BranchExpansionRequest,
    Citation,
    KnowledgeNode,
    ResearchRequest,
    ResearchResult,
)
from app.core.config import settings
from app.persistence.models import BranchExpansionResponse, ResearchSession
from app.persistence.repository import PersistenceError
from app.persistence.runtime import get_repository
from app.retrieval.chroma import ChromaEvidenceIndex, EvidenceIndexError
from app.retrieval.embeddings import (
    EmbeddingError,
    OpenAICompatibleEmbeddingProvider,
)
from app.retrieval.providers import DuckDuckGoProvider, TavilyProvider
from app.retrieval.service import RetrievalService
from app.services.branch_expansion import BranchExpansionError, expand_branch
from app.services.model import ConfigurationError, OpenAICompatibleModel
from app.workflow.graph import run_workflow

router = APIRouter(prefix="/api")


def _tree_citations(node: KnowledgeNode) -> list[Citation]:
    citations = list(node.citations)
    for child in node.children:
        citations.extend(_tree_citations(child))
    return citations


def _research_model() -> OpenAICompatibleModel:
    return OpenAICompatibleModel(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        api_key=settings.llm_api_key,
    )


@router.post("/research", response_model=ResearchResult)
async def research(request: ResearchRequest) -> ResearchResult:
    if not settings.llm_model or not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="Research model is not configured")
    repository = get_repository()
    session = ResearchSession(
        session_id=str(uuid4()),
        request=request,
        status="running",
        started_at=datetime.now(timezone.utc),
    )
    try:
        await repository.create(session)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="Research session persistence is unavailable"
        ) from exc
    try:
        # The graph makes blocking network calls (search, LLM, embeddings,
        # Chroma); run it off the event loop so other requests stay responsive.
        state = await asyncio.to_thread(
            run_workflow,
            request,
            RetrievalService(TavilyProvider(), DuckDuckGoProvider()),
            _research_model(),
            ChromaEvidenceIndex(
                OpenAICompatibleEmbeddingProvider(
                    base_url=settings.embedding_base_url,
                    model=settings.embedding_model,
                    api_key=settings.embedding_api_key,
                    dimensions=settings.embedding_dimensions,
                    timeout=settings.embedding_timeout_seconds,
                    batch_size=settings.embedding_batch_size,
                ),
                path=settings.chroma_path,
                collection_name=settings.chroma_collection,
            ),
            run_id=session.session_id,
        )
        result = ResearchResult(
            run_id=session.session_id,
            request=request,
            sources=state.get("sources", []),
            evidence=state.get("evidence", []),
            findings=state.get("findings", []),
            critic=state["critic"],
            tree=state["tree"],
            refinement_iterations=state.get("refinement_iterations", 0),
            warnings=state.get("warnings", []),
        )
        session.status = "completed"
        session.updated_at = datetime.now(timezone.utc)
        session.completed_at = session.updated_at
        session.sources = result.sources
        session.evidence = result.evidence
        session.final_synthesis = result.findings
        session.tree = result.tree
        session.citations = _tree_citations(result.tree.root)
        session.completion_metadata = {
            "refinement_iterations": result.refinement_iterations,
            "source_count": len(result.sources),
            "evidence_count": len(result.evidence),
            "finding_count": len(result.findings),
        }
        try:
            await repository.update(session)
        except PersistenceError as exc:
            raise HTTPException(
                status_code=503,
                detail="Research completed but session persistence failed",
            ) from exc
        return result
    except ConfigurationError as exc:
        await _mark_failed(repository, session)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (EmbeddingError, EvidenceIndexError) as exc:
        await _mark_failed(repository, session)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        await _mark_failed(repository, session)
        raise
    except Exception as exc:
        await _mark_failed(repository, session)
        raise HTTPException(
            status_code=502, detail="Research workflow failed; session marked failed"
        ) from exc


async def _mark_failed(repository, session: ResearchSession) -> None:
    session.status = "failed"
    session.updated_at = datetime.now(timezone.utc)
    session.errors = ["Research workflow failed"]
    try:
        await repository.update(session)
    except PersistenceError:
        return


def _expansion_dependencies():
    return (
        RetrievalService(TavilyProvider(), DuckDuckGoProvider()),
        _research_model(),
        ChromaEvidenceIndex(
            OpenAICompatibleEmbeddingProvider(
                base_url=settings.embedding_base_url,
                model=settings.embedding_model,
                api_key=settings.embedding_api_key,
                dimensions=settings.embedding_dimensions,
                timeout=settings.embedding_timeout_seconds,
                batch_size=settings.embedding_batch_size,
            ),
            path=settings.chroma_path,
            collection_name=settings.chroma_collection,
        ),
    )


@router.post("/research/expand", response_model=BranchExpansionResponse)
async def expand_research_branch(
    request: BranchExpansionRequest,
) -> BranchExpansionResponse:
    """Research one node of an existing session more deeply and merge it in."""
    try:
        return await expand_branch(request, get_repository(), _expansion_dependencies)
    except BranchExpansionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/research/{session_id}", response_model=ResearchSession)
async def get_research_session(session_id: str) -> ResearchSession:
    try:
        session = await get_repository().get(session_id)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
    if session is None:
        raise HTTPException(status_code=404, detail="Research session not found")
    return session


@router.get("/research", response_model=list[ResearchSession])
async def list_research_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[ResearchSession]:
    try:
        return await get_repository().list(limit=limit, offset=offset)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
