import asyncio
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
    monkeypatch.setenv("ARBOR_EMBEDDING_MODEL", "test-embedding")
    monkeypatch.setenv("ARBOR_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setattr(
        research_route, "ChromaEvidenceIndex", lambda *args, **kwargs: object()
    )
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
        },
    )
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/research", json={"topic": "a real topic"})
    assert response.status_code == 200
    assert response.json()["tree"]["root"]["node_id"] == "root"
    stored_rows = await repository.list(limit=10, offset=0)
    assert len(stored_rows) == 1
    assert stored_rows[0].status == "completed"


@pytest.mark.asyncio
async def test_session_get_and_list_endpoints(monkeypatch):
    repository = InMemorySessionRepository()
    await repository.create(
        ResearchSession(session_id="run-1", request={"topic": "stored topic"})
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
    monkeypatch.setenv("ARBOR_EMBEDDING_MODEL", "test-embedding")
    monkeypatch.setenv("ARBOR_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setattr(
        research_route, "ChromaEvidenceIndex", lambda *args, **kwargs: object()
    )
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
