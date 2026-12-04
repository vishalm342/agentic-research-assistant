"""FastAPI application entry point for Arbor."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router
from app.api.routes.research import router as research_router
from app.core.config import settings
from app.persistence.repository import PersistenceError
from app.persistence.runtime import close_repository, get_repository

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Check persistence at startup without making unavailable Mongo fatal.

    Research runs live in this process. Any session still marked running or
    expanding at startup was orphaned by a restart (e.g. ``--reload``), so it
    is repaired instead of showing as in progress forever.
    """
    try:
        repository = get_repository()
        await repository.ping()
        repaired = await repository.mark_interrupted()
        if repaired:
            logger.warning("Marked %d interrupted research session(s)", repaired)
    except PersistenceError:
        # The process remains live; /ready exposes the unavailable dependency.
        pass
    yield
    await close_repository()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
# Auth is a bearer token, not a cookie, so credentialed CORS is not needed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip().rstrip("/")
        for origin in settings.cors_origins.split(",")
        if origin.strip()
    ],
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(health_router)
app.include_router(research_router)
