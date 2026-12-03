"""Regressions for the deep-research recovery: dates, empty evidence, retries.

Everything here is mocked; no live search, LLM or embedding provider is used.
"""

from datetime import date

import httpx
import pytest
from test_stream_progress import SOURCE, Model, chunk

from app.api.routes import research as research_route
from app.contracts import ResearchRequest
from app.main import app
from app.persistence.repository import InMemorySessionRepository
from app.retrieval.embeddings import EmbeddingError
from app.retrieval.service import RetrievalService, SearchHit, published_day
from app.workflow import graph, progress

DIMENSIONS = 1024


# --- Root cause: Tavily RFC 1123 dates were treated as unknown ---------------


def test_published_day_parses_tavily_rfc1123_and_iso_dates():
    assert published_day("Thu, 31 Aug 2023 00:00:00 GMT") == date(2023, 8, 31)
    assert published_day("Thu, 23 Jul 2026 22:41:35 GMT") == date(2026, 7, 23)
    assert published_day("2025-04-01T12:00:00Z") == date(2025, 4, 1)
    assert published_day("2025-04-01") == date(2025, 4, 1)
    assert published_day(None) is None
    assert published_day("") is None
    assert published_day("sometime last year") is None


class _Client:
    def __init__(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def get(self, url):
        class Response:
            text = "<p>Evidence passage with enough readable text for the test.</p>"

            def raise_for_status(self):
                pass

        return Response()


def test_date_range_keeps_tavily_hits_with_rfc1123_dates(monkeypatch):
    """The exact failing run: deep depth with a 2016-2026 date range."""

    class Tavily:
        supports_domain_filter = True
        supports_date_filter = True

        def search(self, query, request):
            return [
                SearchHit(
                    "https://a.example/1", "a", "", "Thu, 31 Aug 2023 00:00:00 GMT"
                ),
                SearchHit(
                    "https://b.example/2", "b", "", "Wed, 18 Jun 2025 00:00:00 GMT"
                ),
                SearchHit(
                    "https://c.example/3", "c", "", "Mon, 01 Jan 2001 00:00:00 GMT"
                ),
                SearchHit("https://d.example/4", "d", ""),
            ]

    class Fallback:
        def search(self, query, request):
            raise AssertionError("fallback must not run when primary returns hits")

    monkeypatch.setattr("app.retrieval.service.httpx.Client", _Client)
    service = RetrievalService(Tavily(), Fallback())
    request = ResearchRequest(
        topic="generative AI in customer support",
        depth="deep",
        constraints={"start_date": "2016-12-01", "end_date": "2026-12-03"},
    )
    sources, evidence, _ = service.retrieve(request, "run")
    assert [str(s.url) for s in sources] == [
        "https://a.example/1",
        "https://b.example/2",
    ]
    assert evidence
    meta = service.last_metadata
    assert meta["search_results"] == 4
    assert meta["date_excluded"] == 1
    assert meta["unknown_date_excluded"] == 1


# --- Zero evidence must stop the run with a terminal, explained failure -------


class EmptyRetriever:
    last_metadata = {
        "search_results": 8,
        "domain_excluded": 0,
        "date_excluded": 0,
        "unknown_date_excluded": 8,
    }

    def retrieve(self, request, run_id, branch_id=None):
        progress.report("search", total=0)
        return [], [], ["Excluded 8 result(s) with no verifiable publication date."]


class RecordingIndex:
    def __init__(self):
        self.rows, self.queries = [], 0

    def upsert(self, chunks):
        self.rows.extend(chunks)

    def query(self, query, run_id, limit=8):
        self.queries += 1
        return [row for row in self.rows if row.run_id == run_id]


class ForbiddenModel:
    def synthesize(self, request, evidence):
        raise AssertionError("synthesis must not run without evidence")

    def critique(self, request, findings, evidence):
        raise AssertionError("critique must not run without evidence")


async def _stream(monkeypatch, retriever, model, index, body=None):
    repository = InMemorySessionRepository()
    monkeypatch.setattr(research_route.settings, "llm_model", "m")
    monkeypatch.setattr(research_route.settings, "llm_api_key", "k")
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    monkeypatch.setattr(
        research_route,
        "stream_workflow",
        lambda request, *a, run_id, **k: graph.stream_workflow(
            request, retriever, model, index, run_id=run_id
        ),
    )
    monkeypatch.setattr(research_route, "ChromaEvidenceIndex", lambda *a, **k: None)
    monkeypatch.setattr(research_route, "_embedding_provider", lambda: None)
    monkeypatch.setattr(research_route, "RetrievalService", lambda *a, **k: None)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/research/stream",
            json=body or {"topic": "topic", "depth": "deep", "max_refinements": 3},
        )
    events = [
        line.removeprefix("event: ")
        for line in response.text.splitlines()
        if line.startswith("event:")
    ]
    session = (await repository.list(limit=1, offset=0))[0]
    return events, response.text, session


@pytest.mark.asyncio
async def test_zero_evidence_emits_terminal_failure_without_critic_loop(monkeypatch):
    index = RecordingIndex()
    events, body, session = await _stream(
        monkeypatch, EmptyRetriever(), ForbiddenModel(), index
    )
    assert events[-1] == "failed"
    assert "synthesis_progress" not in events
    assert "critic_progress" not in events
    assert index.queries == 0  # no embedding calls for an empty run
    assert "Search returned 8 result(s)" in body
    assert "8 with no verifiable publication date" in body
    assert session.status == "failed"
    assert "No usable evidence" in session.errors[0]


@pytest.mark.asyncio
async def test_refinement_pass_without_new_evidence_still_completes(monkeypatch):
    """Empty *later* passes keep earlier evidence; only an empty run fails."""

    class FirstPassOnly:
        last_metadata = {}

        def __init__(self):
            self.calls = 0

        def retrieve(self, request, run_id, branch_id=None, research_focus=None):
            self.calls += 1
            if self.calls == 1:
                return [SOURCE], [chunk(run_id)], []
            return [], [], ["No usable evidence was retrieved."]

    class ReviseOnce(Model):
        def critique(self, request, findings, evidence):
            from app.contracts import CriticResult

            return CriticResult(
                decision="revise",
                evidence_coverage=0.5,
                source_quality=0.5,
                missing_aspects=["costs"],
            )

    retriever = FirstPassOnly()
    events, _, session = await _stream(
        monkeypatch,
        retriever,
        ReviseOnce(),
        RecordingIndex(),
        body={"topic": "topic", "max_refinements": 1},
    )
    assert retriever.calls == 2  # bounded: exactly one refinement
    assert events[-1] == "completed"
    assert session.status == "completed"


# --- Provider failures are visible and actionable ----------------------------


@pytest.mark.asyncio
async def test_embedding_failure_reason_reaches_failed_event(monkeypatch):
    class Failing(RecordingIndex):
        def upsert(self, chunks):
            raise EmbeddingError(
                "Voyage embedding request failed (HTTPStatusError HTTP 429). "
                "Voyage rate limit still exceeded after 63s of retries"
            )

    class OneSource:
        last_metadata = {}

        def retrieve(self, request, run_id, branch_id=None):
            return [SOURCE], [chunk(run_id)], []

    events, body, session = await _stream(monkeypatch, OneSource(), Model(), Failing())
    assert events[-1] == "failed"
    assert "Voyage rate limit still exceeded" in body
    assert session.status == "failed"
    assert "Voyage rate limit" in session.errors[0]
