"""Readable four-responsibility LangGraph with a bounded critic loop."""

from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.contracts import (
    KnowledgeNode,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
)
from app.retrieval.chroma import EvidenceIndex
from app.retrieval.service import Retriever, SearchError
from app.services.model import StructuredResearchModel
from app.workflow.expansion import (
    MIN_UNUSED_INDEXED_SOURCES,
    BranchContext,
    branch_finding_id,
    citations_for,
    finding_node,
    merge_subtree,
)
from app.workflow.state import ResearchState


def build_graph(
    retriever: Retriever,
    model: StructuredResearchModel,
    evidence_index: EvidenceIndex,
):
    def branch_researcher(state: ResearchState, branch: BranchContext) -> dict:
        """Prefer the session's indexed evidence; search the web only if needed.

        On the first pass, indexed evidence is enough when it contains at least
        MIN_UNUSED_INDEXED_SOURCES sources not already cited by the selected
        subtree. A critic-requested refinement always adds web research.
        """
        request, run_id = state["request"], state["run_id"]
        if state.get("refinement_iterations", 0) == 0:
            indexed = evidence_index.query(request.topic, run_id)
            unused = {item.source_id for item in indexed} - branch.subtree_source_ids
            if len(unused) >= MIN_UNUSED_INDEXED_SOURCES:
                return {"branch_web_research": False}
        try:
            sources, evidence, warnings = retriever.retrieve(
                request, run_id, branch_id=branch.target_node_id
            )
        except SearchError as exc:
            return {
                "branch_web_research": True,
                "warnings": [f"Branch web research failed: {exc}"],
            }
        # Sources already indexed for this session keep their original chunks
        # and provenance; only genuinely new evidence is indexed for the branch.
        evidence = [
            item for item in evidence if item.source_id not in branch.indexed_source_ids
        ]
        evidence_index.upsert(evidence)
        return {
            "sources": sources,
            "evidence": evidence,
            "warnings": warnings,
            "branch_web_research": True,
        }

    def researcher(state: ResearchState) -> dict:
        if state.get("branch") is not None:
            return branch_researcher(state, state["branch"])
        sources, evidence, warnings = retriever.retrieve(
            state["request"], state["run_id"]
        )
        evidence_index.upsert(evidence)
        return {"sources": sources, "evidence": evidence, "warnings": warnings}

    def synthesizer(state: ResearchState) -> dict:
        evidence = evidence_index.query(state["request"].topic, state["run_id"])
        evidence_by_id = {item.evidence_id: item for item in evidence}
        findings = [
            ResearchFinding.model_validate(item)
            for item in model.synthesize(state["request"], evidence)
        ]
        for finding in findings:
            if not set(finding.evidence_ids).issubset(evidence_by_id):
                raise ValueError(f"Finding {finding.finding_id} cites unknown evidence")
            evidence_sources = {
                evidence_by_id[item].source_id for item in finding.evidence_ids
            }
            if not set(finding.source_ids).issubset(evidence_sources):
                raise ValueError(f"Finding {finding.finding_id} cites unknown source")
        branch = state.get("branch")
        if branch is not None:
            # Model IDs such as "f1" would collide with the original run's
            # findings; branch findings get content-derived IDs instead.
            findings = [
                finding.model_copy(
                    update={
                        "finding_id": branch_finding_id(
                            branch.target_node_id, finding.claim
                        )
                    }
                )
                for finding in findings
            ]
        update = {"findings": findings}
        if not evidence:
            update["warnings"] = ["No relevant indexed evidence was retrieved."]
        return update

    def critic(state: ResearchState) -> dict:
        result = model.critique(
            state["request"],
            state.get("findings", []),
            evidence_index.query(state["request"].topic, state["run_id"]),
        )
        iteration = state.get("refinement_iterations", 0) + (
            1 if result.decision == "revise" else 0
        )
        return {
            "critic": result,
            "refinement_iterations": iteration,
            "refinement_requested": result.decision == "revise",
        }

    def branch_organizer(state: ResearchState, branch: BranchContext) -> dict:
        sources = {source.source_id: source for source in branch.known_sources}
        sources.update(
            {source.source_id: source for source in state.get("sources", [])}
        )
        candidates = [
            finding_node(finding, branch.target_node_id, sources)
            for finding in state.get("findings", [])
        ]
        tree, added = merge_subtree(branch.tree, branch.target_node_id, candidates)
        return {"tree": tree, "added_node_ids": added}

    def organizer(state: ResearchState) -> dict:
        if state.get("branch") is not None:
            return branch_organizer(state, state["branch"])
        request = state["request"]
        sources = {source.source_id: source for source in state.get("sources", [])}
        children = []
        for finding in state.get("findings", []):
            citations = citations_for(finding, sources)
            children.append(
                KnowledgeNode(
                    node_id=f"node_{finding.finding_id}",
                    parent_id="root",
                    title=finding.claim[:100],
                    insight=finding.claim,
                    source_ids=finding.source_ids,
                    citations=citations,
                    relevance_score=finding.relevance_score,
                    confidence_score=finding.confidence_score,
                )
            )
        root = KnowledgeNode(
            node_id="root",
            title=request.topic,
            insight=f"Evidence-backed findings about {request.topic}.",
            children=children,
            source_ids=list(sources),
            relevance_score=1,
            confidence_score=(
                sum(x.confidence_score for x in children) / len(children)
                if children
                else 0
            ),
        )
        return {"tree": KnowledgeTree(topic=request.topic, root=root)}

    def route(state: ResearchState) -> str:
        if (
            state.get("refinement_requested")
            and state.get("refinement_iterations", 0)
            <= state["request"].max_refinements
        ):
            return "researcher"
        return "organizer"

    graph = StateGraph(ResearchState)
    graph.add_node("researcher", researcher)
    graph.add_node("synthesizer", synthesizer)
    graph.add_node("critic_agent", critic)
    graph.add_node("organizer", organizer)
    graph.add_edge(START, "researcher")
    graph.add_edge("researcher", "synthesizer")
    graph.add_edge("synthesizer", "critic_agent")
    graph.add_conditional_edges(
        "critic_agent", route, {"researcher": "researcher", "organizer": "organizer"}
    )
    graph.add_edge("organizer", END)
    return graph.compile()


def run_workflow(
    request: ResearchRequest,
    retriever: Retriever,
    model: StructuredResearchModel,
    evidence_index: EvidenceIndex,
    run_id: str | None = None,
) -> dict:
    return build_graph(retriever, model, evidence_index).invoke(
        {
            "run_id": run_id or str(uuid4()),
            "request": request,
            "refinement_iterations": 0,
            "warnings": [],
        }
    )


def stream_workflow(
    request: ResearchRequest,
    retriever: Retriever,
    model: StructuredResearchModel,
    evidence_index: EvidenceIndex,
    run_id: str | None = None,
):
    """Yield validated LangGraph state snapshots after each executed node."""
    yield from build_graph(retriever, model, evidence_index).stream(
        {
            "run_id": run_id or str(uuid4()),
            "request": request,
            "refinement_iterations": 0,
            "warnings": [],
        },
        stream_mode="values",
    )


def run_branch_expansion(
    request: ResearchRequest,
    branch: BranchContext,
    retriever: Retriever,
    model: StructuredResearchModel,
    evidence_index: EvidenceIndex,
    run_id: str,
) -> dict:
    """Run the same four-agent graph focused on one node of an existing tree."""
    return build_graph(retriever, model, evidence_index).invoke(
        {
            "run_id": run_id,
            "request": request,
            "branch": branch,
            "refinement_iterations": 0,
            "warnings": [],
            "added_node_ids": [],
            "branch_web_research": False,
        }
    )
