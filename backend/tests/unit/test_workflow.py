from app.contracts import (
    CriticResult,
    EvidenceChunk,
    ResearchFinding,
    ResearchRequest,
    SourceRecord,
)
from app.workflow.graph import run_workflow
from app.workflow.state import merge_findings

SOURCE = SourceRecord(source_id="s1", url="https://example.com/a", title="Example")
EVIDENCE = EvidenceChunk(
    evidence_id="e1",
    source_id="s1",
    text="This is enough evidence text for a deterministic test.",
)
FINDING = ResearchFinding(
    finding_id="f1",
    claim="Evidence supports the test claim.",
    evidence_ids=["e1"],
    source_ids=["s1"],
    relevance_score=0.9,
    confidence_score=0.8,
)


class FakeRetriever:
    def __init__(self):
        self.calls = 0

    def retrieve(self, request):
        self.calls += 1
        return [SOURCE], [EVIDENCE], []


class FakeModel:
    def __init__(self):
        self.critiques = iter(["revise", "accept"])

    def synthesize(self, request, evidence):
        return [FINDING]

    def critique(self, request, findings, evidence):
        return CriticResult(
            decision=next(self.critiques), evidence_coverage=0.9, source_quality=0.8
        )


def test_reducers_replace_duplicate_ids_without_growth():
    assert merge_findings([FINDING], [FINDING]) == [FINDING]


def test_graph_refines_once_then_organizes_tree():
    retriever = FakeRetriever()
    state = run_workflow(
        ResearchRequest(topic="test topic", max_refinements=1), retriever, FakeModel()
    )
    assert retriever.calls == 2
    assert state["refinement_iterations"] == 1
    assert state["tree"].root.children[0].citations[0].source_id == "s1"
