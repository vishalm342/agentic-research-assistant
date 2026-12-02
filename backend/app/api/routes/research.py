"""First real research API endpoint."""

import os

from fastapi import APIRouter, HTTPException

from app.contracts import ResearchRequest, ResearchResult
from app.core.config import settings
from app.retrieval.chroma import ChromaEvidenceIndex, EvidenceIndexError
from app.retrieval.embeddings import (
    EmbeddingError,
    OpenAICompatibleEmbeddingProvider,
)
from app.retrieval.providers import DuckDuckGoProvider, TavilyProvider
from app.retrieval.service import RetrievalService
from app.services.model import ConfigurationError, OpenAICompatibleModel
from app.workflow.graph import run_workflow

router = APIRouter(prefix="/api")


@router.post("/research", response_model=ResearchResult)
async def research(request: ResearchRequest) -> ResearchResult:
    if not os.getenv("ARBOR_LLM_MODEL") or not os.getenv("ARBOR_LLM_API_KEY"):
        raise HTTPException(status_code=503, detail="Research model is not configured")
    try:
        state = run_workflow(
            request,
            RetrievalService(TavilyProvider(), DuckDuckGoProvider()),
            OpenAICompatibleModel(),
            ChromaEvidenceIndex(
                OpenAICompatibleEmbeddingProvider(
                    base_url=settings.embedding_base_url,
                    model=settings.embedding_model,
                    api_key=settings.embedding_api_key,
                    dimensions=settings.embedding_dimensions,
                ),
                path=settings.chroma_path,
                collection_name=settings.chroma_collection,
            ),
        )
        return ResearchResult(
            run_id=state["run_id"],
            request=request,
            sources=state.get("sources", []),
            evidence=state.get("evidence", []),
            findings=state.get("findings", []),
            critic=state["critic"],
            tree=state["tree"],
            refinement_iterations=state.get("refinement_iterations", 0),
            warnings=state.get("warnings", []),
        )
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (EmbeddingError, EvidenceIndexError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Research workflow failed: {exc}"
        ) from exc
