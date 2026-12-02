import httpx
import pytest

from app.api.routes import research as research_route
from app.contracts import CriticResult, KnowledgeNode, KnowledgeTree
from app.main import app


@pytest.mark.asyncio
async def test_research_returns_configuration_error_without_model(monkeypatch):
    monkeypatch.delenv("ARBOR_LLM_MODEL", raising=False)
    monkeypatch.delenv("ARBOR_LLM_API_KEY", raising=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/research", json={"topic": "a real topic"})
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_research_returns_validated_result(monkeypatch):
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
    monkeypatch.setenv("ARBOR_LLM_MODEL", "test-model")
    monkeypatch.setenv("ARBOR_LLM_API_KEY", "test-key")
    monkeypatch.setenv("ARBOR_EMBEDDING_MODEL", "test-embedding")
    monkeypatch.setenv("ARBOR_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setattr(
        research_route, "ChromaEvidenceIndex", lambda *args, **kwargs: object()
    )
    monkeypatch.setattr(
        research_route,
        "run_workflow",
        lambda *args: {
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
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/research", json={"topic": "a real topic"})
    assert response.status_code == 200
    assert response.json()["tree"]["root"]["node_id"] == "root"
