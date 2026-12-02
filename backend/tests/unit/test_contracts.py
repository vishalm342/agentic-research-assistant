import pytest
from pydantic import ValidationError

from app.contracts import KnowledgeNode, KnowledgeTree, ResearchFinding, ResearchRequest


def test_request_rejects_blank_topic_and_invalid_depth() -> None:
    with pytest.raises(ValidationError):
        ResearchRequest(topic="", depth="medium")
    with pytest.raises(ValidationError):
        ResearchRequest(topic="valid topic", depth="extreme")


def test_scores_are_bounded_and_tree_root_has_no_parent() -> None:
    with pytest.raises(ValidationError):
        ResearchFinding(
            finding_id="f1",
            claim="A sufficiently long claim",
            evidence_ids=["e1"],
            source_ids=["s1"],
            relevance_score=1.2,
            confidence_score=0.5,
        )
    with pytest.raises(ValidationError):
        KnowledgeTree(
            topic="x",
            root=KnowledgeNode(
                node_id="root", parent_id="other", title="x", insight="y"
            ),
        )
