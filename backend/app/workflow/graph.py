"""Readable four-responsibility LangGraph with a bounded critic loop."""

from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.contracts import (
    Citation,
    KnowledgeNode,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
)
from app.retrieval.chroma import EvidenceIndex
from app.retrieval.service import Retriever
from app.services.model import StructuredResearchModel
from app.workflow.state import ResearchState


def build_graph(
    retriever: Retriever,
    model: StructuredResearchModel,
    evidence_index: EvidenceIndex,
):
    def researcher(state: ResearchState) -> dict:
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

    def organizer(state: ResearchState) -> dict:
        request = state["request"]
        sources = {source.source_id: source for source in state.get("sources", [])}
        children = []
        for finding in state.get("findings", []):
            citations = [
                Citation(source_id=sid, url=sources[sid].url, title=sources[sid].title)
                for sid in finding.source_ids
                if sid in sources
            ]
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
