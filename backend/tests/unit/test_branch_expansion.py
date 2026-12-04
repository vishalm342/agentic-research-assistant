"""Deterministic tests for adaptive branch expansion (no live services)."""

import httpx
import pytest

from app.api.routes import research as research_route
from app.contracts import (
    BranchExpansionRequest,
    Citation,
    CriticResult,
    EvidenceChunk,
    KnowledgeNode,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
    SourceRecord,
)
from app.main import app
from app.persistence.models import ResearchSession
from app.persistence.repository import InMemorySessionRepository, PersistenceError
from app.retrieval.chroma import EvidenceIndexError
from app.retrieval.service import SearchError
from app.services.branch_expansion import (
    ExpansionInProgress,
    ExpansionNodeNotFound,
    ExpansionPersistenceError,
    ExpansionSessionNotFound,
    ExpansionWorkflowError,
    SessionNotExpandable,
    expand_branch,
)
from app.workflow.expansion import (
    branch_finding_id,
    build_expansion_request,
    find_path,
    merge_subtree,
)

RUN = "session-1"


def source(sid: str) -> SourceRecord:
    return SourceRecord(source_id=sid, url=f"https://example.com/{sid}", title=sid)


def chunk(sid: str, branch_id: str | None = None) -> EvidenceChunk:
    return EvidenceChunk(
        evidence_id=f"{sid}:chunk:0",
        source_id=sid,
        source_url=f"https://example.com/{sid}",
        source_title=sid,
        chunk_index=0,
        run_id=RUN,
        branch_id=branch_id,
        text=f"Evidence passage from {sid} with enough deterministic text.",
    )


def node(node_id: str, parent: str, claim: str, sids: list[str], children=()):
    return KnowledgeNode(
        node_id=node_id,
        parent_id=parent,
        title=claim[:100],
        insight=claim,
        source_ids=sids,
        citations=[
            Citation(source_id=s, url=f"https://example.com/{s}", title=s) for s in sids
        ],
        relevance_score=0.8,
        confidence_score=0.7,
        children=list(children),
    )


def base_tree() -> KnowledgeTree:
    a = node(
        "node_a",
        "root",
        "Branch A claim about the topic.",
        ["s1"],
        [node("node_a1", "node_a", "Existing child of branch A.", ["s1"])],
    )
    b = node("node_b", "root", "Branch B claim that must stay intact.", ["s2"])
    root = KnowledgeNode(
        node_id="root",
        title="test topic",
        insight="Evidence-backed findings about test topic.",
        children=[a, b],
        source_ids=["s1", "s2"],
        relevance_score=1,
        confidence_score=0.7,
    )
    return KnowledgeTree(topic="test topic", root=root)


def base_session(status: str = "completed") -> ResearchSession:
    return ResearchSession(
        session_id=RUN,
        owner_uid="test-user",
        request=ResearchRequest(topic="test topic"),
        status=status,
        sources=[source("s1"), source("s2")],
        evidence=[chunk("s1"), chunk("s2")],
        tree=base_tree(),
    )


class FakeIndex:
    def __init__(self, rows=(), fail=False):
        self.rows = {item.evidence_id: item for item in rows}
        self.fail = fail
        self.upserted = []

    def upsert(self, chunks):
        if self.fail:
            raise EvidenceIndexError("Chroma is down")
        self.upserted.extend(chunks)
        self.rows.update({item.evidence_id: item for item in chunks})

    def query(self, query, run_id, limit=8):
        if self.fail:
            raise EvidenceIndexError("Chroma is down")
        return [row for row in self.rows.values() if row.run_id == run_id][:limit]


class FakeRetriever:
    def __init__(self, sources=(), fail=False):
        self.sources = list(sources)
        self.fail = fail
        self.calls = []

    def retrieve(self, request, run_id, branch_id=None):
        self.calls.append((request.topic, branch_id))
        if self.fail:
            raise SearchError("all providers down")
        return (
            [s.model_copy() for s in self.sources],
            [chunk(s.source_id, branch_id) for s in self.sources],
            [],
        )


class FakeModel:
    """Cites the first evidence passages it receives with the given claims."""

    def __init__(self, claims, critiques=("accept",), fail=False):
        self.claims = claims
        self.critiques = iter(critiques)
        self.fail = fail
        self.topics = []

    def synthesize(self, request, evidence):
        self.topics.append(request.topic)
        if self.fail:
            raise RuntimeError("model returned malformed JSON")
        findings = []
        for index, claim in enumerate(self.claims):
            if not evidence:
                break
            item = evidence[index % len(evidence)]
            findings.append(
                ResearchFinding(
                    finding_id=f"f{index + 1}",
                    claim=claim,
                    evidence_ids=[item.evidence_id],
                    source_ids=[item.source_id],
                    relevance_score=0.9,
                    confidence_score=0.6,
                )
            )
        return findings

    def critique(self, request, findings, evidence):
        return CriticResult(
            decision=next(self.critiques, "accept"),
            evidence_coverage=0.8,
            source_quality=0.7,
        )


async def seeded(session=None) -> InMemorySessionRepository:
    repository = InMemorySessionRepository()
    await repository.create(session or base_session())
    return repository


def deps(retriever, model, index):
    return lambda: (retriever, model, index)


def expansion(node_id="node_a", **kwargs) -> BranchExpansionRequest:
    return BranchExpansionRequest(session_id=RUN, node_id=node_id, **kwargs)


def nodes_by_id(tree: KnowledgeTree) -> dict[str, KnowledgeNode]:
    result = {}

    def walk(item):
        result[item.node_id] = item
        for child in item.children:
            walk(child)

    walk(tree.root)
    return result


# --- Pure merge behaviour -------------------------------------------------


def test_merge_subtree_preserves_unaffected_branches_and_ids():
    tree = base_tree()
    before = tree.model_dump()
    new = node("node_new", "ignored", "A brand new deeper claim.", ["s3"])
    merged, added = merge_subtree(tree, "node_a", [new])

    assert added == ["node_new"]
    assert tree.model_dump() == before  # input not mutated
    by_id = nodes_by_id(merged)
    assert by_id["node_b"] == tree.root.children[1]
    assert by_id["node_a1"] == tree.root.children[0].children[0]
    assert [c.node_id for c in by_id["node_a"].children] == ["node_a1", "node_new"]
    assert by_id["node_new"].parent_id == "node_a"


def test_merge_subtree_skips_duplicate_ids_and_claims():
    tree = base_tree()
    candidates = [
        node("node_a1", "node_a", "Different text, same id.", ["s1"]),
        node("node_x", "node_a", "  branch b CLAIM that must stay intact. ", ["s2"]),
        node("node_y", "node_a", "Fresh claim one.", ["s3"]),
        node("node_z", "node_a", "fresh claim one.", ["s3"]),
    ]
    merged, added = merge_subtree(tree, "node_a", candidates)
    assert added == ["node_y"]
    assert len(nodes_by_id(merged)) == len(nodes_by_id(tree)) + 1


def test_expansion_request_uses_node_and_parent_context():
    request = build_expansion_request(
        ResearchRequest(topic="test topic", max_refinements=0),
        base_tree(),
        "node_a1",
        "focus on costs",
        2,
    )
    assert request.topic.startswith("Existing child of branch A.; focus on costs")
    assert "Branch A claim about the topic." in request.topic
    assert "test topic" in request.topic
    assert request.max_refinements == 2


# --- Service: success paths ----------------------------------------------


@pytest.mark.asyncio
async def test_targeted_expansion_with_web_research_merges_and_persists():
    repository = await seeded()
    index = FakeIndex([chunk("s1"), chunk("s2")])
    retriever = FakeRetriever([source("s1"), source("s3"), source("s4")])
    model = FakeModel(["New deeper claim backed by fresh evidence."])

    response = await expand_branch(
        expansion(instructions="look deeper"), repository, deps(retriever, model, index)
    )

    # Only s2 is unused by branch A's subtree, so web research was needed.
    assert response.status == "completed"
    assert response.expansion.web_research is True
    assert retriever.calls == [(retriever.calls[0][0], "node_a")]
    assert "look deeper" in model.topics[0]
    expected_id = "node_" + branch_finding_id(
        "node_a", "New deeper claim backed by fresh evidence."
    )
    assert response.expansion.added_node_ids == [expected_id]
    # Already-indexed s1 is not re-indexed; new sources carry the branch id.
    assert {c.source_id for c in index.upserted} == {"s3", "s4"}
    assert all(c.branch_id == "node_a" for c in index.upserted)

    stored = await repository.get(RUN)
    assert stored.status == "completed"
    assert stored.tree == response.session.tree
    added = nodes_by_id(stored.tree)[expected_id]
    assert added.parent_id == "node_a"
    assert added.citations[0].url is not None
    assert [s.source_id for s in stored.sources] == ["s1", "s2", "s3", "s4"]
    assert len({e.evidence_id for e in stored.evidence}) == len(stored.evidence)
    assert stored.expansions[-1].new_source_ids == ["s3", "s4"]
    assert stored.final_synthesis[-1].finding_id == expected_id[len("node_") :]
    assert stored.completion_metadata["expansion_count"] == 1


@pytest.mark.asyncio
async def test_expansion_reuses_indexed_evidence_without_web_search():
    session = base_session()
    session.sources.append(source("s3"))
    session.evidence.append(chunk("s3"))
    repository = await seeded(session)
    index = FakeIndex([chunk("s1"), chunk("s2"), chunk("s3")])
    retriever = FakeRetriever([source("s9")])
    model = FakeModel(["Claim synthesized only from indexed evidence."])

    response = await expand_branch(
        expansion("node_a"), repository, deps(retriever, model, index)
    )

    assert response.status == "completed"
    assert response.expansion.web_research is False
    assert retriever.calls == []
    assert index.upserted == []


@pytest.mark.asyncio
async def test_critic_revision_triggers_branch_web_research():
    session = base_session()
    session.sources.append(source("s3"))
    session.evidence.append(chunk("s3"))
    repository = await seeded(session)
    index = FakeIndex([chunk("s1"), chunk("s2"), chunk("s3")])
    retriever = FakeRetriever([source("s5")])
    model = FakeModel(["Revised branch claim."], critiques=("revise", "accept"))

    response = await expand_branch(
        expansion("node_a", max_refinements=1),
        repository,
        deps(retriever, model, index),
    )
    assert len(retriever.calls) == 1
    assert response.expansion.refinement_iterations == 1
    assert response.expansion.web_research is True


@pytest.mark.asyncio
async def test_sparse_evidence_returns_no_new_findings_and_keeps_tree():
    repository = await seeded()
    original = (await repository.get(RUN)).tree
    response = await expand_branch(
        expansion("node_b"),
        repository,
        deps(FakeRetriever(fail=True), FakeModel([]), FakeIndex()),
    )
    assert response.status == "no_new_findings"
    assert any("Branch web research failed" in w for w in response.expansion.warnings)
    stored = await repository.get(RUN)
    assert stored.tree == original
    assert stored.status == "completed"
    assert stored.expansions[-1].status == "no_new_findings"


@pytest.mark.asyncio
async def test_repeated_identical_request_is_reported_as_duplicate():
    repository = await seeded()
    retriever = FakeRetriever([source("s3")])
    model = FakeModel(["Deduplicated deeper claim."])
    index = FakeIndex([chunk("s1")])
    first = await expand_branch(
        expansion(instructions="Costs"), repository, deps(retriever, model, index)
    )
    second = await expand_branch(
        expansion(instructions="  costs "), repository, deps(retriever, model, index)
    )
    assert first.status == "completed"
    assert second.status == "duplicate"
    assert second.expansion.expansion_id == first.expansion.expansion_id
    assert len(retriever.calls) == 1


@pytest.mark.asyncio
async def test_re_expansion_with_same_claims_adds_no_duplicate_nodes():
    repository = await seeded()
    claim = "Same claim found twice."
    model_deps = deps(FakeRetriever([source("s3")]), FakeModel([claim]), FakeIndex())
    await expand_branch(expansion(instructions="first"), repository, model_deps)
    model_deps = deps(FakeRetriever([source("s3")]), FakeModel([claim]), FakeIndex())
    second = await expand_branch(
        expansion(instructions="second"), repository, model_deps
    )
    assert second.status == "no_new_findings"
    tree = (await repository.get(RUN)).tree
    claims = [n.insight for n in nodes_by_id(tree).values()]
    assert claims.count(claim) == 1


# --- Service: validation and failure paths ------------------------------


@pytest.mark.asyncio
async def test_unknown_session_and_node_are_rejected():
    repository = await seeded()
    never = deps(None, None, None)
    with pytest.raises(ExpansionSessionNotFound):
        await expand_branch(
            BranchExpansionRequest(session_id="missing", node_id="node_a"),
            repository,
            never,
        )
    with pytest.raises(ExpansionNodeNotFound):
        await expand_branch(expansion("node_missing"), repository, never)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,error",
    [("running", SessionNotExpandable), ("expanding", ExpansionInProgress)],
)
async def test_session_must_be_completed(status, error):
    repository = await seeded(base_session(status))
    with pytest.raises(error):
        await expand_branch(expansion(), repository, deps(None, None, None))


@pytest.mark.asyncio
async def test_model_failure_preserves_tree_and_records_failure():
    repository = await seeded()
    original = (await repository.get(RUN)).tree
    with pytest.raises(ExpansionWorkflowError) as caught:
        await expand_branch(
            expansion(),
            repository,
            deps(
                FakeRetriever([source("s3")]), FakeModel(["x"], fail=True), FakeIndex()
            ),
        )
    assert caught.value.status_code == 502
    stored = await repository.get(RUN)
    assert stored.tree == original
    assert stored.status == "completed"
    assert stored.expansions[-1].status == "failed"


@pytest.mark.asyncio
async def test_chroma_failure_is_503_and_releases_lock():
    repository = await seeded()
    with pytest.raises(ExpansionWorkflowError) as caught:
        await expand_branch(
            expansion(),
            repository,
            deps(FakeRetriever(), FakeModel(["x"]), FakeIndex(fail=True)),
        )
    assert caught.value.status_code == 503
    assert (await repository.get(RUN)).status == "completed"


class FailingUpdateRepository(InMemorySessionRepository):
    async def update(self, session):
        raise PersistenceError("write failed")


@pytest.mark.asyncio
async def test_persistence_failure_keeps_previous_tree_and_releases_lock():
    repository = FailingUpdateRepository()
    await repository.create(base_session())
    original = (await repository.get(RUN)).tree
    with pytest.raises(ExpansionPersistenceError):
        await expand_branch(
            expansion(),
            repository,
            deps(
                FakeRetriever([source("s3")]),
                FakeModel(["Unsaved claim."]),
                FakeIndex(),
            ),
        )
    stored = await repository.get(RUN)
    assert stored.tree == original
    assert stored.status == "completed"


@pytest.mark.asyncio
async def test_status_transition_acts_as_lock():
    repository = await seeded()
    assert await repository.transition_status(RUN, "completed", "expanding")
    assert not await repository.transition_status(RUN, "completed", "expanding")
    assert find_path((await repository.get(RUN)).tree, "node_a1")[-1].node_id == (
        "node_a1"
    )


# --- API -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_expand_endpoint_returns_updated_session(monkeypatch):
    repository = await seeded()
    monkeypatch.setattr(research_route, "get_repository", lambda: repository)
    monkeypatch.setattr(
        research_route,
        "_expansion_dependencies",
        deps(
            FakeRetriever([source("s3")]), FakeModel(["API level claim."]), FakeIndex()
        ),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ok = await client.post(
            "/api/research/expand", json={"session_id": RUN, "node_id": "node_b"}
        )
        missing = await client.post(
            "/api/research/expand", json={"session_id": RUN, "node_id": "nope"}
        )
        invalid = await client.post("/api/research/expand", json={"session_id": RUN})
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "completed"
    added = body["expansion"]["added_node_ids"][0]
    node_b = body["session"]["tree"]["root"]["children"][1]
    assert node_b["children"][0]["node_id"] == added
    assert missing.status_code == 404
    assert invalid.status_code == 422
