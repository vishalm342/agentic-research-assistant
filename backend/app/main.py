"""FastAPI application entry point for Arbor."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.health import router as health_router
from app.api.routes.research import router as research_router
from app.core.config import settings
from app.persistence.repository import PersistenceError
from app.persistence.runtime import close_repository, get_repository


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Check persistence at startup without making unavailable Mongo fatal."""
    try:
        await get_repository().ping()
    except PersistenceError:
        # The process remains live; /ready exposes the unavailable dependency.
        pass
    yield
    await close_repository()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.include_router(health_router)
app.include_router(research_router)
