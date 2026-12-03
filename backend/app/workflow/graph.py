"""Readable four-responsibility LangGraph with a bounded critic loop."""

import inspect
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.contracts import (
    KnowledgeNode,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
)
from app.core.research_budget import budget_for_depth
from app.retrieval.chroma import EvidenceIndex
from app.retrieval.service import NoEvidenceError, Retriever, SearchError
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


def _retrieve(retriever, request, run_id, branch_id=None, focus=None):
    kwargs = {"branch_id": branch_id} if branch_id is not None else {}
    parameters = inspect.signature(retriever.retrieve).parameters
    if focus and "research_focus" in parameters:
        kwargs["research_focus"] = focus
    return retriever.retrieve(request, run_id, **kwargs)


def _no_evidence_message(metadata: dict, warnings: list[str]) -> str:
    parts = ["No usable evidence was retrieved, so the research cannot continue."]
    if "search_results" in metadata:
        parts.append(f"Search returned {metadata['search_results']} result(s).")
    excluded = [
        f"{metadata[key]} {label}"
        for key, label in (
            ("domain_excluded", "outside the preferred domains"),
            ("date_excluded", "outside the date range"),
            ("unknown_date_excluded", "with no verifiable publication date"),
        )
        if metadata.get(key)
    ]
    if excluded:
        parts.append(
            "Excluded: " + "; ".join(excluded) + ". Try widening the constraints."
        )
    details = [
        warning
        for warning in warnings
        if not warning.startswith(("Excluded ", "No usable evidence"))
    ]
    if details:
        parts.append("Details: " + "; ".join(details[:3]))
    return " ".join(parts)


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
        if not state.get("refinement_requested"):
            indexed = evidence_index.query(request.topic, run_id)
            unused = {item.source_id for item in indexed} - branch.subtree_source_ids
            if len(unused) >= MIN_UNUSED_INDEXED_SOURCES:
                return {"branch_web_research": False}
        try:
            sources, evidence, warnings = _retrieve(
                retriever,
                request,
                run_id,
                branch.target_node_id,
                state.get("refinement_focus", []),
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
            "refinement_iterations": state.get("refinement_iterations", 0)
            + int(state.get("refinement_requested", False)),
            "research_metadata": getattr(retriever, "last_metadata", {}),
            "research_passes": state.get("research_passes", 0) + 1,
        }

    def researcher(state: ResearchState) -> dict:
        if state.get("branch") is not None:
            return branch_researcher(state, state["branch"])
        sources, evidence, warnings = _retrieve(
            retriever,
            state["request"],
            state["run_id"],
            focus=state.get("refinement_focus", []),
        )
        if not evidence and not state.get("evidence"):
            # Synthesis, critique and refinement cannot ground anything without
            # evidence; stop with the actual reason instead of looping on it.
            raise NoEvidenceError(
                _no_evidence_message(getattr(retriever, "last_metadata", {}), warnings)
            )
        evidence_index.upsert(evidence)
        return {
            "sources": sources,
            "evidence": evidence,
            "warnings": warnings,
            "research_metadata": getattr(retriever, "last_metadata", {}),
            "refinement_iterations": state.get("refinement_iterations", 0)
            + int(state.get("refinement_requested", False)),
            "research_passes": state.get("research_passes", 0) + 1,
        }

    def synthesizer(state: ResearchState) -> dict:
        request = state["request"]
        query = " ".join(
            [
                request.topic,
                *request.constraints.aspects,
                *state.get("refinement_focus", []),
            ]
        )
        evidence = evidence_index.query(
            query,
            state["run_id"],
            limit=budget_for_depth(request.depth).retrieval_top_k,
        )
        evidence_by_id = {item.evidence_id: item for item in evidence}
        findings: list[ResearchFinding] = []
        dropped = 0
        for raw in model.synthesize(state["request"], evidence):
            finding = ResearchFinding.model_validate(raw)
            # Keep only citations to passages actually supplied; derive the
            # sources from those passages so a finding can never cite a source
            # it was not grounded in. Findings left without evidence are dropped.
            cited = [eid for eid in finding.evidence_ids if eid in evidence_by_id]
            if not cited:
                dropped += 1
                continue
            sources = list(
                dict.fromkeys(evidence_by_id[eid].source_id for eid in cited)
            )
            findings.append(
                finding.model_copy(
                    update={"evidence_ids": cited, "source_ids": sources}
                )
            )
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
        update: dict = {
            "findings": findings,
            "synthesis_passes": state.get("synthesis_passes", 0) + 1,
        }
        warnings = []
        if not evidence:
            warnings.append("No relevant indexed evidence was retrieved.")
        if dropped:
            warnings.append(
                f"Dropped {dropped} finding(s) that cited no supplied evidence."
            )
        if warnings:
            update["warnings"] = warnings
        return update

    def critic(state: ResearchState) -> dict:
        result = model.critique(
            state["request"],
            state.get("findings", []),
            evidence_index.query(
                " ".join(
                    [
                        state["request"].topic,
                        *state["request"].constraints.aspects,
                        *state.get("refinement_focus", []),
                    ]
                ),
                state["run_id"],
                limit=budget_for_depth(state["request"].depth).retrieval_top_k,
            ),
        )
        current = state.get("refinement_iterations", 0)
        will_refine = (
            result.decision == "revise" and current < state["request"].max_refinements
        )
        focus = list(
            dict.fromkeys(
                [*result.missing_aspects, *result.issues, *result.unsupported_claims]
            )
        )[:5]
        if will_refine and not focus:
            focus = [
                "Find additional evidence that addresses the Critic's coverage "
                "or support concerns."
            ]
        return {
            "critic": result,
            "refinement_requested": will_refine,
            "refinement_focus": focus if will_refine else [],
            "research_metadata": getattr(
                retriever, "last_metadata", state.get("research_metadata", {})
            ),
            "critic_passes": state.get("critic_passes", 0) + 1,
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
            and state.get("refinement_iterations", 0) < state["request"].max_refinements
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
            "refinement_focus": [],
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
            "refinement_focus": [],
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
            "refinement_focus": [],
            "warnings": [],
            "added_node_ids": [],
            "branch_web_research": False,
        }
    )
