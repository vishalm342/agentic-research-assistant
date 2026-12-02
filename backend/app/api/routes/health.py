"""Health-check endpoint."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    """Return the liveness status of the backend process."""
    return {"status": "ok", "service": "arbor-backend"}
