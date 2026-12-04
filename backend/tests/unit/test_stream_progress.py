"""In-node progress events and responsive cancel through the real LangGraph."""

import httpx
import pytest

from app.api.routes import research as research_route
from app.contracts import CriticResult, EvidenceChunk, ResearchFinding, SourceRecord
from app.main import app
from app.persistence.repository import InMemorySessionRepository
from app.workflow import graph
from app.workflow.progress import report

SOURCE = SourceRecord(source_id="s1", url="https://example.com/a", title="Example")


def chunk(run_id: str) -> EvidenceChunk:
    return EvidenceChunk(
        evidence_id="s1:chunk:0",
        source_id="s1",
        source_url="https://example.com/a",
        source_title="Example",
        chunk_index=0,
        run_id=run_id,
        text="Evidence text that is long enough for the contract.",
    )


class Retriever:
    def __init__(self, cancel_after_first: bool = False):
        self.cancel_after_first = cancel_after_first

    def retrieve(self, request, run_id, branch_id=None):
        report("search", total=2)
        report("fetch", done=1, total=2, passages=1)
        if self.cancel_after_first:
            research_route._active_runs[run_id].set()  # user presses Stop
        report("fetch", done=2, total=2, passages=1)  # cancel lands here
        return [SOURCE], [chunk(run_id)], []


class Index:
    def __init__(self):
        self.rows = []

    def upsert(self, chunks):
        report("embed", done=0, total=len(chunks))
        self.rows.extend(chunks)
        report("embed", done=len(chunks), total=len(chunks))

    def query(self, query, run_id, limit=8):
        return [row for row in self.rows if row.run_id == run_id]


class Model:
    def synthesize(self, request, evidence):
        return [
            ResearchFinding(
                finding_id="f1",
                claim="A grounded claim from the evidence.",
                evidence_ids=[evidence[0].evidence_id],
                source_ids=["s1"],
                relevance_score=0.9,
                confidence_score=0.8,
            )
        ]

    def critique(self, request, findings, evidence):
        return CriticResult(decision="accept", evidence_coverage=1, source_quality=1)


async def run_stream(monkeypatch, retriever):
    repository = InMemorySessionRepository()
    monkeypatch.setattr(research_route.settings, "llm_model", "m")
    monkeypatch.setattr(research_route.settings, "llm_api_key", "k")
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    monkeypatch.setattr(
        research_route,
        "stream_workflow",
        lambda request, *a, run_id, **k: graph.stream_workflow(
            request, retriever, Model(), Index(), run_id=run_id
        ),
    )
    # Constructing the real adapters must not need live configuration.
    monkeypatch.setattr(research_route, "ChromaEvidenceIndex", lambda *a, **k: None)
    monkeypatch.setattr(
        research_route, "_embedding_provider", lambda: None
    )
    monkeypatch.setattr(research_route, "RetrievalService", lambda *a, **k: None)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/research/stream", json={"topic": "topic"})
    events = [
        line.removeprefix("event: ")
        for line in response.text.splitlines()
        if line.startswith("event:")
    ]
    return events, response.text, repository


@pytest.mark.asyncio
async def test_researcher_progress_is_streamed_before_node_finishes(monkeypatch):
    events, body, repository = await run_stream(monkeypatch, Retriever())
    first_progress = events.index("research_activity")
    assert first_progress < events.index("synthesis_progress")
    assert events.count("research_activity") == 5  # search, 2 fetch, 2 embed
    assert '"stage":"embed","done":1,"total":1' in body
    assert events[-1] == "completed"
    stored = await repository.list(limit=1, offset=0, owner_uid="test-user")
    assert stored[0].status == "completed"


@pytest.mark.asyncio
async def test_cancel_interrupts_inside_researcher_node(monkeypatch):
    events, body, repository = await run_stream(
        monkeypatch, Retriever(cancel_after_first=True)
    )
    assert events[-1] == "cancelled"
    assert "synthesis_progress" not in events and "completed" not in events
    assert events.count("research_activity") == 2  # stopped at the third report
    stored = await repository.list(limit=1, offset=0, owner_uid="test-user")
    assert stored[0].status != "completed"
