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
    source_url="https://example.com/a",
    source_title="Example",
    chunk_index=0,
    run_id="run-1",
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

    def retrieve(self, request, run_id):
        self.calls += 1
        return [SOURCE], [EVIDENCE.model_copy(update={"run_id": run_id})], []


class FakeModel:
    def __init__(self):
        self.critiques = iter(["revise", "accept"])

    def synthesize(self, request, evidence):
        return [FINDING]

    def critique(self, request, findings, evidence):
        return CriticResult(
            decision=next(self.critiques), evidence_coverage=0.9, source_quality=0.8
        )


class FakeIndex:
    def __init__(self):
        self.rows = {}

    def upsert(self, chunks):
        self.rows.update({chunk.evidence_id: chunk for chunk in chunks})

    def query(self, query, run_id, limit=8):
        return [chunk for chunk in self.rows.values() if chunk.run_id == run_id][:limit]


def test_reducers_replace_duplicate_ids_without_growth():
    assert merge_findings([FINDING], [FINDING]) == [FINDING]


def test_graph_refines_once_then_organizes_tree():
    retriever = FakeRetriever()
    state = run_workflow(
        ResearchRequest(topic="test topic", max_refinements=1),
        retriever,
        FakeModel(),
        FakeIndex(),
    )
    assert retriever.calls == 2
    assert state["refinement_iterations"] == 1
    assert state["tree"].root.children[0].citations[0].source_id == "s1"


def test_critic_feedback_guides_one_real_additional_research_pass():
    class FocusRetriever(FakeRetriever):
        def __init__(self):
            super().__init__()
            self.focuses = []

        def retrieve(self, request, run_id, research_focus=None):
            self.focuses.append(research_focus or [])
            return super().retrieve(request, run_id)

    class FocusModel(FakeModel):
        def critique(self, request, findings, evidence):
            result = next(self.critiques)
            if result == "revise":
                return CriticResult(
                    decision="revise",
                    evidence_coverage=0.5,
                    source_quality=0.8,
                    missing_aspects=["compare retrieval latency"],
                )
            return CriticResult(
                decision="accept", evidence_coverage=1, source_quality=1
            )

    retriever = FocusRetriever()
    state = run_workflow(
        ResearchRequest(topic="test topic", max_refinements=1),
        retriever,
        FocusModel(),
        FakeIndex(),
    )
    assert retriever.calls == 2
    assert retriever.focuses == [[], ["compare retrieval latency"]]
    assert state["refinement_iterations"] == 1
