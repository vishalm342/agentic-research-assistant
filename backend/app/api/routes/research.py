"""First real research API endpoint."""

import asyncio
import json
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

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
from app.workflow.graph import run_workflow, stream_workflow

router = APIRouter(prefix="/api")
_stream_tasks: set[asyncio.Task] = set()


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


def _sse(event_type: str, data: dict) -> str:
    payload = {"event_type": event_type, "data": data}
    return (
        f"event: {event_type}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"
    )


def _result_from_state(session: ResearchSession, state: dict) -> ResearchResult:
    result = ResearchResult(
        run_id=session.session_id,
        request=session.request,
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
    return result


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
        result = _result_from_state(session, state)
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


def _stream_worker(request, session_id: str, queue: asyncio.Queue, loop) -> None:
    """Consume the synchronous graph once and bridge snapshots to asyncio."""
    try:
        iterator = stream_workflow(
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
            run_id=session_id,
        )
        for state in iterator:
            loop.call_soon_threadsafe(queue.put_nowait, ("state", state))
        loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
    except (ConfigurationError, EmbeddingError, EvidenceIndexError):
        loop.call_soon_threadsafe(queue.put_nowait, ("unavailable", None))
    except Exception:
        loop.call_soon_threadsafe(queue.put_nowait, ("failed", None))


async def _produce_stream(
    queue: asyncio.Queue,
    session: ResearchSession,
    request: ResearchRequest,
    repository,
) -> None:
    """Run the blocking graph off-loop and persist even if the client leaves."""
    await queue.put(_sse("session_started", {"session_id": session.session_id}))
    loop = asyncio.get_running_loop()
    try:
        worker_queue = asyncio.Queue()
        worker = asyncio.create_task(
            asyncio.to_thread(_stream_worker, request, session.session_id, worker_queue, loop)
        )
        last_state = None
        saw_findings = False
        saw_critic = False
        saw_tree = False
        while True:
            kind, item = await worker_queue.get()
            if kind == "done":
                break
            if kind in {"unavailable", "failed"}:
                raise RuntimeError(kind)
            last_state = item
            if not saw_findings and item.get("findings"):
                saw_findings = True
                await queue.put(
                    _sse(
                        "synthesis_progress",
                        {
                            "session_id": session.session_id,
                            "finding_count": len(item["findings"]),
                        },
                    )
                )
            elif not saw_findings:
                await queue.put(
                    _sse(
                        "research_progress",
                        {
                            "session_id": session.session_id,
                            "source_count": len(item.get("sources", [])),
                            "evidence_count": len(item.get("evidence", [])),
                        },
                    )
                )
            if not saw_critic and item.get("critic") is not None:
                saw_critic = True
                critic = item["critic"]
                await queue.put(
                    _sse(
                        "critic_progress",
                        {
                            "session_id": session.session_id,
                            "decision": critic.decision,
                            "refinement_iterations": item.get(
                                "refinement_iterations", 0
                            ),
                        },
                    )
                )
            if not saw_tree and item.get("tree") is not None:
                saw_tree = True
                await queue.put(
                    _sse(
                        "tree_update",
                        {
                            "session_id": session.session_id,
                            "tree": item["tree"].model_dump(mode="json"),
                        },
                    )
                )
        await worker
        _result_from_state(session, last_state or {})
        await repository.update(session)
        await queue.put(
            _sse(
                "completed",
                {
                    "session_id": session.session_id,
                    "result_ref": f"/api/research/{session.session_id}",
                },
            )
        )
    except asyncio.CancelledError:
        # The producer is deliberately retained for client disconnect safety.
        raise
    except (ConfigurationError, EmbeddingError, EvidenceIndexError):
        await _mark_failed(repository, session)
        await queue.put(
            _sse(
                "failed",
                {
                    "session_id": session.session_id,
                    "error": "Research workflow unavailable",
                },
            )
        )
    except Exception:
        await _mark_failed(repository, session)
        await queue.put(
            _sse(
                "failed",
                {"session_id": session.session_id, "error": "Research workflow failed"},
            )
        )
    finally:
        await queue.put(None)


async def _stream_events(request: Request, queue: asyncio.Queue):
    while True:
        event = await queue.get()
        if event is None:
            return
        yield event


@router.post("/research/stream")
async def research_stream(request: ResearchRequest, http_request: Request):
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
    queue = asyncio.Queue()
    task = asyncio.create_task(_produce_stream(queue, session, request, repository))
    _stream_tasks.add(task)
    task.add_done_callback(_stream_tasks.discard)
    return StreamingResponse(
        _stream_events(http_request, queue),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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
