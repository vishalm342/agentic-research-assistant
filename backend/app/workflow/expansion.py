"""Branch-expansion context, stable IDs, and pure knowledge-tree merge helpers.

The LangGraph nodes in ``app.workflow.graph`` switch to branch mode when the
state carries a ``BranchContext``. Everything in this module is deterministic
and side-effect free so merge behaviour can be tested without providers.
"""

from __future__ import annotations

import hashlib

from pydantic import BaseModel, Field

from app.contracts import (
    Citation,
    KnowledgeNode,
    KnowledgeTree,
    ResearchFinding,
    ResearchRequest,
    SourceRecord,
)

# Reuse indexed evidence without web research only when it offers at least this
# many sources that the selected subtree does not already cite.
MIN_UNUSED_INDEXED_SOURCES = 2


class ExpansionError(ValueError):
    """The requested expansion target is invalid for the given tree."""


class NodeNotFound(ExpansionError):
    pass


class BranchContext(BaseModel):
    """Everything the graph needs to research one node of an existing tree."""

    target_node_id: str
    tree: KnowledgeTree
    known_sources: list[SourceRecord] = Field(default_factory=list)
    indexed_source_ids: set[str] = Field(default_factory=set)
    subtree_source_ids: set[str] = Field(default_factory=set)


def normalize_text(text: str) -> str:
    return " ".join(text.lower().split())


def find_path(tree: KnowledgeTree, node_id: str) -> list[KnowledgeNode]:
    """Return root→node path, or raise ``NodeNotFound``."""

    def walk(node: KnowledgeNode, path: list[KnowledgeNode]):
        path = [*path, node]
        if node.node_id == node_id:
            return path
        for child in node.children:
            found = walk(child, path)
            if found:
                return found
        return None

    path = walk(tree.root, [])
    if path is None:
        raise NodeNotFound(f"Node {node_id!r} does not exist in the session tree")
    return path


def iter_nodes(node: KnowledgeNode):
    yield node
    for child in node.children:
        yield from iter_nodes(child)


def branch_finding_id(target_node_id: str, claim: str) -> str:
    """Stable, content-based ID so a repeated claim maps to the same node."""
    digest = hashlib.sha1(
        f"{target_node_id}|{normalize_text(claim)}".encode(), usedforsecurity=False
    ).hexdigest()[:12]
    return f"fnd_{digest}"


def build_expansion_request(
    base: ResearchRequest,
    tree: KnowledgeTree,
    node_id: str,
    instructions: str | None,
    max_refinements: int,
) -> ResearchRequest:
    """Turn the selected node and its ancestors into a focused research request.

    The derived ``topic`` is used as the web-search query, the Chroma query,
    and the model topic, so it is kept short: node title, optional focus, and
    the nearest non-root parent plus the session topic as context.
    """
    path = find_path(tree, node_id)
    node = path[-1]
    parts = [node.title if node.parent_id is not None else tree.topic]
    if instructions:
        parts.append(instructions)
    context: list[str] = []
    if len(path) > 2:  # nearest parent that is not the root
        context.append(path[-2].title)
    if node.parent_id is not None:
        context.append(tree.topic)
    if context:
        parts.append("context: " + " / ".join(context))
    topic = "; ".join(part.strip() for part in parts if part.strip())[:500]
    return base.model_copy(update={"topic": topic, "max_refinements": max_refinements})


def build_branch_context(
    tree: KnowledgeTree,
    node_id: str,
    sources: list[SourceRecord],
    indexed_source_ids: set[str],
) -> BranchContext:
    target = find_path(tree, node_id)[-1]
    subtree_sources = {
        source_id for node in iter_nodes(target) for source_id in node.source_ids
    }
    return BranchContext(
        target_node_id=node_id,
        tree=tree,
        known_sources=sources,
        indexed_source_ids=indexed_source_ids,
        subtree_source_ids=subtree_sources,
    )


def citations_for(
    finding: ResearchFinding, sources: dict[str, SourceRecord]
) -> list[Citation]:
    return [
        Citation(source_id=sid, url=sources[sid].url, title=sources[sid].title)
        for sid in dict.fromkeys(finding.source_ids)
        if sid in sources
    ]


def finding_node(
    finding: ResearchFinding, parent_id: str, sources: dict[str, SourceRecord]
) -> KnowledgeNode:
    return KnowledgeNode(
        node_id=f"node_{finding.finding_id}",
        parent_id=parent_id,
        title=finding.claim[:100],
        insight=finding.claim,
        source_ids=list(dict.fromkeys(finding.source_ids)),
        citations=citations_for(finding, sources),
        relevance_score=finding.relevance_score,
        confidence_score=finding.confidence_score,
    )


def merge_subtree(
    tree: KnowledgeTree, target_node_id: str, new_nodes: list[KnowledgeNode]
) -> tuple[KnowledgeTree, list[str]]:
    """Attach new children under the target without touching other branches.

    A candidate is skipped when its node ID or its normalized insight already
    exists anywhere in the tree, or repeats an earlier candidate. Existing
    nodes, IDs and parent links are never rewritten; the input tree is not
    mutated. Returns the merged, re-validated tree and the IDs actually added.
    """
    merged = tree.model_copy(deep=True)
    target = find_path(merged, target_node_id)[-1]
    seen_ids = {node.node_id for node in iter_nodes(merged.root)}
    seen_claims = {normalize_text(node.insight) for node in iter_nodes(merged.root)}
    added: list[str] = []
    for candidate in new_nodes:
        claim = normalize_text(candidate.insight)
        if candidate.node_id in seen_ids or claim in seen_claims:
            continue
        node = candidate.model_copy(update={"parent_id": target_node_id})
        target.children.append(node)
        seen_ids.add(node.node_id)
        seen_claims.add(claim)
        added.append(node.node_id)
    return KnowledgeTree.model_validate(merged.model_dump()), added
