"""Stop, rename, delete, and restart-repair of research sessions."""

import httpx
import pytest
import pytest_asyncio

from app.api.routes import research as research_route
from app.contracts import KnowledgeNode, KnowledgeTree, ResearchRequest
from app.main import app
from app.persistence.models import ResearchSession
from app.persistence.repository import INTERRUPTED_ERROR, InMemorySessionRepository


def session(session_id: str, status: str = "completed") -> ResearchSession:
    return ResearchSession(
        session_id=session_id,
        owner_uid="test-user",
        request=ResearchRequest(topic=f"topic {session_id}"),
        status=status,
    )


@pytest_asyncio.fixture
async def client_repo(monkeypatch):
    repository = InMemorySessionRepository()
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    deleted_runs: list[str] = []
    monkeypatch.setattr(
        research_route,
        "delete_run_evidence",
        lambda path, collection, run_id: deleted_runs.append(run_id),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, repository, deleted_runs


@pytest.mark.asyncio
async def test_rename_sets_title_and_survives_later_updates(client_repo):
    client, repository, _ = client_repo
    await repository.create(session("s1"))

    response = await client.patch("/api/research/s1", json={"title": "  My   run "})
    assert response.status_code == 200
    assert response.json()["title"] == "My run"
    assert response.json()["request"]["topic"] == "topic s1"  # topic untouched

    # A workflow write holding a stale copy must not erase the rename.
    stale = session("s1")
    await repository.update(stale)
    assert (await repository.get("s1")).title == "My run"

    assert (
        await client.patch("/api/research/nope", json={"title": "x"})
    ).status_code == 404
    assert (
        await client.patch("/api/research/s1", json={"title": ""})
    ).status_code == 422


@pytest.mark.asyncio
async def test_delete_removes_session_and_chroma_evidence(client_repo):
    client, repository, deleted_runs = client_repo
    await repository.create(session("s1"))
    await repository.create(session("busy", "expanding"))

    assert (await client.delete("/api/research/s1")).status_code == 204
    assert await repository.get("s1") is None
    assert deleted_runs == ["s1"]
    assert (await client.delete("/api/research/s1")).status_code == 404
    assert (await client.delete("/api/research/busy")).status_code == 409


@pytest.mark.asyncio
async def test_cancel_marks_running_session_and_signals_live_run(
    client_repo, monkeypatch
):
    client, repository, _ = client_repo
    await repository.create(session("live", "running"))
    await repository.create(session("orphan", "running"))
    await repository.create(session("done", "completed"))
    flag = research_route.threading.Event()
    monkeypatch.setitem(research_route._active_runs, "live", flag)

    response = await client.post("/api/research/live/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert flag.is_set()

    # A run left behind by a previous process is still stoppable.
    assert (await client.post("/api/research/orphan/cancel")).json()["status"] == (
        "cancelled"
    )
    assert (await client.post("/api/research/done/cancel")).status_code == 409
    assert (await client.post("/api/research/nope/cancel")).status_code == 404


@pytest.mark.asyncio
async def test_stream_stops_at_next_node_when_cancelled(monkeypatch):
    repository = InMemorySessionRepository()
    tree = KnowledgeTree(
        topic="t",
        root=KnowledgeNode(
            node_id="root",
            title="t",
            insight="x",
            relevance_score=1,
            confidence_score=0,
        ),
    )

    def stream_then_cancel(*args, run_id, **kwargs):
        yield {"sources": [], "evidence": []}
        research_route._active_runs[run_id].set()  # user pressed Stop mid-run
        yield {"tree": tree}

    monkeypatch.setattr(research_route.settings, "llm_model", "m")
    monkeypatch.setattr(research_route.settings, "llm_api_key", "k")
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    monkeypatch.setattr(research_route, "_embedding_index", lambda: object())
    monkeypatch.setattr(research_route, "stream_workflow", stream_then_cancel)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/research/stream", json={"topic": "topic"})

    events = [
        line.removeprefix("event: ")
        for line in response.text.splitlines()
        if line.startswith("event:")
    ]
    assert events[-1] == "cancelled"
    assert "completed" not in events and "tree_update" not in events
    stored = (await repository.list(limit=5, offset=0, owner_uid="test-user"))[0]
    assert stored.status != "completed"
    assert stored.session_id not in research_route._active_runs


@pytest.mark.asyncio
async def test_mark_interrupted_repairs_orphaned_sessions():
    repository = InMemorySessionRepository()
    for session_id, status in [
        ("r", "running"),
        ("c", "created"),
        ("e", "expanding"),
        ("ok", "completed"),
    ]:
        await repository.create(session(session_id, status))

    assert await repository.mark_interrupted() == 3
    assert (await repository.get("r")).status == "failed"
    assert (await repository.get("r")).errors == [INTERRUPTED_ERROR]
    assert (await repository.get("c")).status == "failed"
    assert (await repository.get("e")).status == "completed"
    assert (await repository.get("ok")).status == "completed"
    assert await repository.mark_interrupted() == 0
