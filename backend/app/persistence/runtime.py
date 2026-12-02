"""Lazy MongoDB repository construction for startup and API dependency injection."""

from app.core.config import settings
from app.persistence.repository import (
    MongoResearchSessionRepository,
    SessionRepository,
    UnavailableSessionRepository,
)

_repository: SessionRepository | None = None


def get_repository() -> SessionRepository:
    global _repository
    if _repository is None:
        uri = settings.mongodb_uri
        database = settings.mongodb_database
        _repository = (
            MongoResearchSessionRepository(uri, database)
            if uri and database
            else UnavailableSessionRepository()
        )
    return _repository


def set_repository(repository: SessionRepository | None) -> None:
    global _repository
    _repository = repository


async def close_repository() -> None:
    repository = get_repository()
    await repository.close()
