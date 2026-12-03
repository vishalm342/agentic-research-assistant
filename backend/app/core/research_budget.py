"""Deterministic depth budgets shared by retrieval and synthesis."""

from dataclasses import dataclass

from app.contracts import Depth


@dataclass(frozen=True)
class ResearchBudget:
    sources: int
    chunks_per_source: int
    passages: int
    retrieval_top_k: int
    refinement_passes: int


BUDGETS = {
    "shallow": ResearchBudget(3, 4, 12, 4, 1),
    "medium": ResearchBudget(5, 10, 50, 8, 2),
    "deep": ResearchBudget(8, 10, 80, 12, 3),
}


def budget_for_depth(depth: Depth) -> ResearchBudget:
    return BUDGETS[depth]
