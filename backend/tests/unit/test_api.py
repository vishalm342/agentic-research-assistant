import asyncio
import json
import threading

import httpx
import pytest

from app.api.routes import health as health_route
from app.api.routes import research as research_route
from app.contracts import CriticResult, KnowledgeNode, KnowledgeTree
from app.main import app
from app.persistence.models import ResearchSession
from app.persistence.repository import (
    InMemorySessionRepository,
    UnavailableSessionRepository,
)


def _stream_states(tree):
    critic = CriticResult(decision="accept", evidence_coverage=0.8, source_quality=0.9)
    return iter(
        [
            {"sources": [], "evidence": [], "warnings": [], "research_passes": 1},
            {
                "sources": [],
                "evidence": [],
                "findings": ["finding"],
                "synthesis_passes": 1,
            },
            {
                "sources": [],
                "evidence": [],
                "findings": [],
                "critic": critic,
                "refinement_iterations": 0,
                "critic_passes": 1,
                "refinement_requested": False,
            },
            {"critic": critic, "tree": tree, "findings": []},
        ]
    )


def _event_names(body: str):
    return [
        line.removeprefix("event: ")
        for line in body.splitlines()
        if line.startswith("event:")
    ]


def _event_payloads(body: str):
    return [
        json.loads(line.removeprefix("data: "))
        for line in body.splitlines()
        if line.startswith("data:")
    ]


@pytest.mark.asyncio
async def test_research_contract_accepts_functional_scope_controls():
    from app.contracts import ResearchRequest

    request = ResearchRequest.model_validate(
        {
            "topic": "valid topic",
            "depth": "deep",
            "max_refinements": 3,
            "constraints": {
                "domains": ["arxiv.org"],
                "sources": ["peer reviewed"],
                "start_date": "2025-01-01",
                "end_date": "2025-12-31",
            },
        }
    )
    assert request.depth == "deep"
    assert request.constraints.domains == ["arxiv.org"]


@pytest.mark.asyncio
async def test_research_returns_configuration_error_without_model(monkeypatch):
    monkeypatch.setattr(research_route.settings, "llm_model", None)
    monkeypatch.setattr(research_route.settings, "llm_api_key", None)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/research", json={"topic": "a real topic"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Research model is not configured"


@pytest.mark.asyncio
async def test_research_returns_validated_result(monkeypatch):
    repository = InMemorySessionRepository()
    tree = KnowledgeTree(
        topic="a real topic",
        root=KnowledgeNode(
            node_id="root",
            title="a real topic",
            insight="grounded",
            relevance_score=1,
            confidence_score=0,
        ),
    )
    monkeypatch.setattr(research_route.settings, "llm_model", "test-model")
    monkeypatch.setattr(research_route.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(research_route, "_embedding_index", lambda: object())
    monkeypatch.setattr(
        research_route,
        "run_workflow",
        lambda *args, **kwargs: {
            "run_id": "run-1",
            "sources": [],
            "evidence": [],
            "findings": [],
            "critic": CriticResult(
                decision="accept", evidence_coverage=0, source_quality=0
            ),
            "tree": tree,
            "refinement_iterations": 0,
            "warnings": [],
            "research_metadata": {
                "provider_used": "tavily",
                "domain_filter": "not_requested",
            },
        },
    )
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/research", json={"topic": "a real topic"})
    assert response.status_code == 200
    assert response.json()["tree"]["root"]["node_id"] == "root"
    stored_rows = await repository.list(limit=10, offset=0, owner_uid="test-user")
    assert len(stored_rows) == 1
    assert stored_rows[0].status == "completed"
    assert stored_rows[0].research_metadata["provider_used"] == "tavily"


@pytest.mark.asyncio
async def test_session_get_and_list_endpoints(monkeypatch):
    repository = InMemorySessionRepository()
    await repository.create(
        ResearchSession(
            session_id="run-1", owner_uid="test-user", request={"topic": "stored topic"}
        )
    )
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        get_response = await client.get("/api/research/run-1")
        list_response = await client.get("/api/research?limit=10")
    assert get_response.status_code == 200
    assert get_response.json()["request"]["topic"] == "stored topic"
    assert list_response.status_code == 200
    assert list_response.json()[0]["session_id"] == "run-1"


@pytest.mark.asyncio
async def test_research_stream_orders_events_and_persists_final_tree(monkeypatch):
    repository = InMemorySessionRepository()
    tree = KnowledgeTree(
        topic="stream topic",
        root=KnowledgeNode(
            node_id="root",
            title="stream topic",
            insight="grounded",
            relevance_score=1,
            confidence_score=0.8,
        ),
    )
    monkeypatch.setattr(research_route.settings, "llm_model", "test-model")
    monkeypatch.setattr(research_route.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    monkeypatch.setattr(research_route, "_embedding_index", lambda: object())
    monkeypatch.setattr(
        research_route, "stream_workflow", lambda *a, **k: _stream_states(tree)
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/research/stream", json={"topic": "stream topic"}
        )

    names = _event_names(response.text)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert names == [
        "session_started",
        "research_progress",
        "synthesis_progress",
        "critic_progress",
        "tree_update",
        "completed",
    ]
    payloads = _event_payloads(response.text)
    assert all(set(payload) == {"event_type", "data"} for payload in payloads)
    assert payloads[-1]["data"]["result_ref"].startswith("/api/research/")
    stored = (await repository.list(limit=10, offset=0, owner_uid="test-user"))[0]
    assert stored.status == "completed"
    assert stored.tree == tree
    assert payloads[4]["data"]["tree"]["root"]["node_id"] == "root"


@pytest.mark.asyncio
async def test_research_stream_failure_is_safe_and_persists_failed_session(monkeypatch):
    repository = InMemorySessionRepository()
    monkeypatch.setattr(research_route.settings, "llm_model", "test-model")
    monkeypatch.setattr(research_route.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    monkeypatch.setattr(research_route, "_embedding_index", lambda: object())

    def failing_stream(*args, **kwargs):
        raise RuntimeError("provider secret must not escape")

    monkeypatch.setattr(research_route, "stream_workflow", failing_stream)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/research/stream", json={"topic": "stream topic"}
        )

    assert response.status_code == 200
    assert _event_names(response.text) == ["session_started", "failed"]
    assert "provider secret" not in response.text
    stored = (await repository.list(limit=10, offset=0, owner_uid="test-user"))[0]
    assert stored.status == "failed"
    assert stored.errors == ["Research workflow failed"]


@pytest.mark.asyncio
async def test_readiness_reports_unavailable_persistence(monkeypatch):
    monkeypatch.setattr(
        health_route,
        "get_repository",
        lambda: UnavailableSessionRepository(),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/ready")
    assert response.status_code == 503
    assert response.json()["detail"] == "MongoDB persistence is unavailable"


@pytest.mark.asyncio
async def test_research_workflow_does_not_block_event_loop(monkeypatch):
    release = threading.Event()
    finished_while_running = []
    tree = KnowledgeTree(
        topic="a real topic",
        root=KnowledgeNode(
            node_id="root",
            title="a real topic",
            insight="grounded",
            relevance_score=1,
            confidence_score=0,
        ),
    )

    def slow_workflow(*args, **kwargs):
        # Blocks its thread until /health has been served concurrently.
        release.wait(timeout=5)
        finished_while_running.append(release.is_set())
        return {
            "critic": CriticResult(
                decision="accept", evidence_coverage=0, source_quality=0
            ),
            "tree": tree,
        }

    monkeypatch.setattr(research_route.settings, "llm_model", "test-model")
    monkeypatch.setattr(research_route.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(research_route, "_embedding_index", lambda: object())
    monkeypatch.setattr(research_route, "run_workflow", slow_workflow)
    repository = InMemorySessionRepository()
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        research_task = asyncio.create_task(
            client.post("/api/research", json={"topic": "a real topic"})
        )
        await asyncio.sleep(0.05)
        health = await asyncio.wait_for(client.get("/health"), timeout=2)
        release.set()
        research = await asyncio.wait_for(research_task, timeout=5)

    assert health.status_code == 200
    assert research.status_code == 200
    assert finished_while_running == [True]
