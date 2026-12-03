import pytest
from pydantic import ValidationError

from app.contracts import KnowledgeNode, KnowledgeTree, ResearchFinding, ResearchRequest


def test_request_rejects_blank_topic_and_invalid_depth() -> None:
    with pytest.raises(ValidationError):
        ResearchRequest(topic="", depth="medium")
    with pytest.raises(ValidationError):
        ResearchRequest(topic="valid topic", depth="extreme")


def test_request_accepts_depth_and_scope_controls() -> None:
    request = ResearchRequest(
        topic="valid topic",
        depth="deep",
        max_refinements=3,
        constraints={
            "domains": [" ARXIV.ORG "],
            "sources": ["peer reviewed"],
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
        },
    )
    assert request.constraints.domains == ["arxiv.org"]
    assert request.constraints.start_date.isoformat() == "2025-01-01"


def test_request_rejects_invalid_dates_domains_and_excess_refinement() -> None:
    with pytest.raises(ValidationError):
        ResearchRequest(
            topic="valid topic",
            constraints={"start_date": "2025-12-31", "end_date": "2025-01-01"},
        )
    with pytest.raises(ValidationError):
        ResearchRequest(
            topic="valid topic", constraints={"domains": ["https://example.org/path"]}
        )
    with pytest.raises(ValidationError):
        ResearchRequest(topic="valid topic", depth="shallow", max_refinements=2)


def test_request_accepts_supported_defaults_and_aspects() -> None:
    request = ResearchRequest(
        topic="valid topic", constraints={"aspects": ["cost", "security"]}
    )
    assert request.depth == "medium"
    assert request.constraints.aspects == ["cost", "security"]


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
