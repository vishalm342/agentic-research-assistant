"""First real research API endpoint."""

import asyncio
import json
import logging
import threading
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth.firebase import AuthUser, current_user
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
from app.retrieval.chroma import (
    ChromaEvidenceIndex,
    EvidenceIndexError,
    delete_run_evidence,
    versioned_collection_name,
)
from app.retrieval.embeddings import EmbeddingError, VoyageEmbeddingProvider
from app.retrieval.providers import DuckDuckGoProvider, TavilyProvider
from app.retrieval.service import NoEvidenceError, RetrievalService, SearchError
from app.services.branch_expansion import BranchExpansionError, expand_branch
from app.services.legacy_claim import claim_legacy_sessions
from app.services.model import (
    ConfigurationError,
    ModelRateLimitError,
    OpenAICompatibleModel,
)
from app.workflow.graph import run_workflow, stream_workflow
from app.workflow.progress import RunCancelled, reporting

# Every research endpoint requires a verified Firebase user.
router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
logger = logging.getLogger(__name__)
_stream_tasks: set[asyncio.Task] = set()
# session_id -> cancel flag for streaming runs owned by this process.
_active_runs: dict[str, threading.Event] = {}
CANCELLED_ERROR = "Stopped by user"
GENERIC_FAILURE = "Research workflow failed"


def _failure_reason(exc: BaseException) -> str | None:
    """A user-safe, actionable reason for known failures; None otherwise.

    These messages are composed by Arbor itself and never contain credentials.
    """
    if isinstance(
        exc, (NoEvidenceError, SearchError, ConfigurationError, ModelRateLimitError)
    ):
        return str(exc)
    cause: BaseException | None = exc
    while cause is not None:
        if isinstance(cause, EmbeddingError):
            return str(cause)
        cause = cause.__cause__
    if isinstance(exc, EvidenceIndexError):
        return "Research workflow unavailable: the evidence index failed"
    return None


class _WorkerFailure(RuntimeError):
    def __init__(self, kind: str, reason: str | None) -> None:
        super().__init__(kind)
        self.kind, self.reason = kind, reason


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


def _embedding_provider() -> VoyageEmbeddingProvider:
    return VoyageEmbeddingProvider(
        model=settings.embedding_model,
        api_key=settings.embedding_api_key,
        dimensions=settings.embedding_dimensions,
        timeout=settings.embedding_timeout_seconds,
        batch_size=settings.embedding_batch_size,
    )


def _embedding_index() -> ChromaEvidenceIndex:
    provider = _embedding_provider()
    return ChromaEvidenceIndex(
        provider,
        path=settings.chroma_path,
        collection_name=versioned_collection_name(
            settings.chroma_collection,
            settings.embedding_provider,
            settings.embedding_model,
            settings.embedding_dimensions,
        ),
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
        research_metadata=state.get("research_metadata", {}),
    )
    session.status = "completed"
    session.updated_at = datetime.now(timezone.utc)
    session.completed_at = session.updated_at
    session.sources = result.sources
    session.evidence = result.evidence
    session.final_synthesis = result.findings
    session.tree = result.tree
    session.research_metadata = result.research_metadata
    session.citations = _tree_citations(result.tree.root)
    session.completion_metadata = {
        "refinement_iterations": result.refinement_iterations,
        "source_count": len(result.sources),
        "evidence_count": len(result.evidence),
        "finding_count": len(result.findings),
        "critic_decision": result.critic.decision,
    }
    return result


@router.post("/research", response_model=ResearchResult)
async def research(
    request: ResearchRequest, user: AuthUser = Depends(current_user)
) -> ResearchResult:
    if not settings.llm_model or not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="Research model is not configured")
    repository = get_repository()
    session = ResearchSession(
        session_id=str(uuid4()),
        owner_uid=user.uid,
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
            _embedding_index(),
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
    except NoEvidenceError as exc:
        await _mark_failed(repository, session, str(exc))
        raise HTTPException(status_code=422, detail=str(exc)) from exc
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


def _stream_worker(
    request,
    session_id: str,
    queue: asyncio.Queue,
    loop,
    cancel: threading.Event | None = None,
) -> None:
    """Consume the synchronous graph once and bridge snapshots to asyncio.

    In-node progress (search, page fetches, embedding batches) is forwarded as
    ("progress", ...) items. A cancel takes effect at the next progress report
    or node boundary; a single in-flight HTTP/LLM call cannot be interrupted.
    """

    def check_cancelled() -> None:
        if cancel is not None and cancel.is_set():
            raise RunCancelled

    def on_progress(stage: str, data: dict) -> None:
        check_cancelled()
        loop.call_soon_threadsafe(queue.put_nowait, ("progress", (stage, data)))

    try:
        with reporting(on_progress, check_cancelled):
            _consume_stream(request, session_id, queue, loop, cancel)
    except RunCancelled:
        loop.call_soon_threadsafe(queue.put_nowait, ("cancelled", None))
    except NoEvidenceError as exc:
        logger.warning("Research run %s: %s", session_id, exc)
        loop.call_soon_threadsafe(queue.put_nowait, ("failed", str(exc)))
    except (ConfigurationError, EmbeddingError, EvidenceIndexError) as exc:
        logger.exception("Research run %s: provider unavailable", session_id)
        loop.call_soon_threadsafe(
            queue.put_nowait, ("unavailable", _failure_reason(exc))
        )
    except Exception as exc:
        # Log the real cause server-side; clients get only a safe reason.
        logger.exception("Research run %s failed", session_id)
        loop.call_soon_threadsafe(queue.put_nowait, ("failed", _failure_reason(exc)))


def _consume_stream(request, session_id: str, queue, loop, cancel) -> None:
    retrieval = RetrievalService(TavilyProvider(), DuckDuckGoProvider())
    model = _research_model()
    index = _embedding_index()
    iterator = stream_workflow(
        request,
        retrieval,
        model,
        index,
        run_id=session_id,
    )
    for state in iterator:
        if cancel is not None and cancel.is_set():
            loop.call_soon_threadsafe(queue.put_nowait, ("cancelled", None))
            return
        loop.call_soon_threadsafe(queue.put_nowait, ("state", state))
    loop.call_soon_threadsafe(queue.put_nowait, ("done", None))


async def _produce_stream(
    queue: asyncio.Queue,
    session: ResearchSession,
    request: ResearchRequest,
    repository,
) -> None:
    """Run the blocking graph off-loop and persist even if the client leaves."""
    await queue.put(_sse("session_started", {"session_id": session.session_id}))
    loop = asyncio.get_running_loop()
    cancel = _active_runs.setdefault(session.session_id, threading.Event())
    try:
        worker_queue = asyncio.Queue()
        worker = asyncio.create_task(
            asyncio.to_thread(
                _stream_worker,
                request,
                session.session_id,
                worker_queue,
                loop,
                cancel,
            )
        )
        last_state = None
        seen_research_pass = 0
        seen_synthesis_pass = 0
        seen_critic_pass = 0
        saw_tree = False
        while True:
            kind, item = await worker_queue.get()
            if kind == "done" or kind == "cancelled":
                break
            if kind == "progress":
                stage, data = item
                await queue.put(
                    _sse(
                        "research_activity",
                        {"session_id": session.session_id, "stage": stage, **data},
                    )
                )
                continue
            if kind in {"unavailable", "failed"}:
                raise _WorkerFailure(kind, item)
            last_state = item
            if item.get("synthesis_passes", 0) > seen_synthesis_pass:
                seen_synthesis_pass = item["synthesis_passes"]
                await queue.put(
                    _sse(
                        "synthesis_progress",
                        {
                            "session_id": session.session_id,
                            "finding_count": len(item["findings"]),
                            "pass": seen_synthesis_pass,
                        },
                    )
                )
            if item.get("research_passes", 0) > seen_research_pass:
                seen_research_pass = item["research_passes"]
                await queue.put(
                    _sse(
                        "research_progress",
                        {
                            "session_id": session.session_id,
                            "source_count": len(item.get("sources", [])),
                            "evidence_count": len(item.get("evidence", [])),
                            "pass": seen_research_pass,
                            "depth": request.depth,
                        },
                    )
                )
            if (
                item.get("critic_passes", 0) > seen_critic_pass
                and item.get("critic") is not None
            ):
                seen_critic_pass = item["critic_passes"]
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
                            "pass": seen_critic_pass,
                            "will_refine": item.get("refinement_requested", False),
                            "focus": item.get("refinement_focus", []),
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
        if cancel.is_set():
            # The cancel endpoint already persisted the cancelled status.
            await queue.put(_sse("cancelled", {"session_id": session.session_id}))
            return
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
    except Exception as exc:
        if cancel.is_set():
            # Stopped (or deleted) by the user: keep the cancelled status.
            await queue.put(_sse("cancelled", {"session_id": session.session_id}))
            return
        if isinstance(exc, _WorkerFailure):
            reason = exc.reason
            unavailable = exc.kind == "unavailable"
        else:
            # e.g. persisting the completed result failed.
            logger.exception("Research run %s failed", session.session_id)
            reason = _failure_reason(exc)
            unavailable = False
        error = reason or (
            "Research workflow unavailable" if unavailable else GENERIC_FAILURE
        )
        await _mark_failed(repository, session, error)
        await queue.put(
            _sse("failed", {"session_id": session.session_id, "error": error})
        )
    finally:
        _active_runs.pop(session.session_id, None)
        await queue.put(None)


async def _stream_events(request: Request, queue: asyncio.Queue):
    while True:
        event = await queue.get()
        if event is None:
            return
        yield event


@router.post("/research/stream")
async def research_stream(
    request: ResearchRequest,
    http_request: Request,
    user: AuthUser = Depends(current_user),
):
    if not settings.llm_model or not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="Research model is not configured")
    repository = get_repository()
    session = ResearchSession(
        session_id=str(uuid4()),
        owner_uid=user.uid,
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
    _active_runs[session.session_id] = threading.Event()
    task = asyncio.create_task(_produce_stream(queue, session, request, repository))
    _stream_tasks.add(task)
    task.add_done_callback(_stream_tasks.discard)
    return StreamingResponse(
        _stream_events(http_request, queue),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _mark_failed(
    repository, session: ResearchSession, error: str = GENERIC_FAILURE
) -> None:
    session.status = "failed"
    session.updated_at = datetime.now(timezone.utc)
    session.errors = [error]
    try:
        await repository.update(session)
    except PersistenceError:
        return


def _expansion_dependencies():
    return (
        RetrievalService(TavilyProvider(), DuckDuckGoProvider()),
        _research_model(),
        _embedding_index(),
    )


@router.post("/research/expand", response_model=BranchExpansionResponse)
async def expand_research_branch(
    request: BranchExpansionRequest, user: AuthUser = Depends(current_user)
) -> BranchExpansionResponse:
    """Research one node of an existing session more deeply and merge it in."""
    await _load_session(request.session_id, user)  # ownership check
    try:
        return await expand_branch(request, get_repository(), _expansion_dependencies)
    except BranchExpansionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


class SessionRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


async def _load_session(session_id: str, user: AuthUser) -> ResearchSession:
    """The session if ``user`` owns it. Someone else's session is reported as
    not found, so session ids cannot be probed."""
    try:
        session = await get_repository().get(session_id)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
    if session is None or session.owner_uid != user.uid:
        raise HTTPException(status_code=404, detail="Research session not found")
    return session


@router.post("/research/{session_id}/cancel", response_model=ResearchSession)
async def cancel_research(
    session_id: str, user: AuthUser = Depends(current_user)
) -> ResearchSession:
    """Stop a running research session.

    A run owned by this process stops at its next agent boundary; a run left
    behind by a previous process is simply marked as stopped.
    """
    session = await _load_session(session_id, user)
    if session.status == "expanding":
        raise HTTPException(
            status_code=409, detail="Branch expansions cannot be stopped"
        )
    if session.status not in ("created", "running"):
        raise HTTPException(status_code=409, detail="Research session is not running")
    flag = _active_runs.get(session_id)
    if flag is not None:
        flag.set()
    session.status = "cancelled"
    session.errors = [CANCELLED_ERROR]
    session.updated_at = datetime.now(timezone.utc)
    try:
        await get_repository().update(session)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
    return session


@router.patch("/research/{session_id}", response_model=ResearchSession)
async def rename_research_session(
    session_id: str, body: SessionRename, user: AuthUser = Depends(current_user)
) -> ResearchSession:
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(status_code=422, detail="Title cannot be blank")
    await _load_session(session_id, user)  # ownership check
    try:
        found = await get_repository().set_title(session_id, title)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
    if not found:
        raise HTTPException(status_code=404, detail="Research session not found")
    return await _load_session(session_id, user)


@router.delete("/research/{session_id}", status_code=204)
async def delete_research_session(
    session_id: str, user: AuthUser = Depends(current_user)
) -> Response:
    """Delete a session and, best-effort, its indexed Chroma evidence."""
    session = await _load_session(session_id, user)
    if session.status == "expanding":
        raise HTTPException(
            status_code=409,
            detail="Wait for the branch expansion to finish before deleting",
        )
    flag = _active_runs.get(session_id)
    if flag is not None:
        flag.set()  # stop a live run owned by this process
    try:
        await get_repository().delete(session_id)
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
    try:
        await asyncio.to_thread(
            delete_run_evidence,
            settings.chroma_path,
            versioned_collection_name(
                settings.chroma_collection,
                settings.embedding_provider,
                settings.embedding_model,
                settings.embedding_dimensions,
            ),
            session_id,
        )
    except Exception:  # the session is gone; leftover vectors are harmless
        logger.warning("Could not delete Chroma evidence for a deleted session")
    return Response(status_code=204)


@router.get("/research/{session_id}", response_model=ResearchSession)
async def get_research_session(
    session_id: str, user: AuthUser = Depends(current_user)
) -> ResearchSession:
    return await _load_session(session_id, user)


@router.get("/research", response_model=list[ResearchSession])
async def list_research_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(current_user),
) -> list[ResearchSession]:
    try:
        await claim_legacy_sessions(get_repository(), user)
        return await get_repository().list(
            limit=limit, offset=offset, owner_uid=user.uid
        )
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
