"""Liveness and persistence-readiness endpoints."""

from fastapi import APIRouter, HTTPException

from app.persistence.repository import PersistenceError
from app.persistence.runtime import get_repository

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    """Return the liveness status of the backend process."""
    return {"status": "ok", "service": "arbor-backend"}


@router.get("/ready")
async def readiness() -> dict[str, str]:
    """Report whether the configured MongoDB persistence is reachable."""
    try:
        await get_repository().ping()
    except PersistenceError as exc:
        raise HTTPException(
            status_code=503, detail="MongoDB persistence is unavailable"
        ) from exc
    return {"status": "ok", "persistence": "ready"}
