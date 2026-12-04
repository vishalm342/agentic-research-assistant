from datetime import datetime, timedelta, timezone

import pytest

from app.contracts import ResearchRequest
from app.persistence.models import ResearchSession
from app.persistence.repository import (
    InMemorySessionRepository,
    PersistenceError,
    SessionNotFound,
)


def session(session_id: str) -> ResearchSession:
    return ResearchSession(
        session_id=session_id,
        owner_uid="test-user",
        request=ResearchRequest(topic=f"topic for {session_id}"),
    )


@pytest.mark.asyncio
async def test_session_create_get_update_and_json_serialization():
    repository = InMemorySessionRepository()
    created = await repository.create(session("run-1"))
    assert (await repository.get("run-1")).session_id == created.session_id

    created.status = "completed"
    created.completed_at = datetime.now(timezone.utc)
    updated = await repository.update(created)

    assert updated.status == "completed"
    assert '"session_id":"run-1"' in updated.model_dump_json()


@pytest.mark.asyncio
async def test_session_duplicate_and_missing_updates_are_safe():
    repository = InMemorySessionRepository()
    await repository.create(session("run-1"))
    with pytest.raises(PersistenceError):
        await repository.create(session("run-1"))
    with pytest.raises(SessionNotFound):
        await repository.update(session("missing"))


@pytest.mark.asyncio
async def test_session_listing_is_recent_first_and_bounded_by_offset():
    repository = InMemorySessionRepository()
    first = session("run-1")
    second = session("run-2")
    second.updated_at = first.updated_at + timedelta(seconds=1)
    await repository.create(first)
    await repository.create(second)
    rows = await repository.list(limit=1, offset=1, owner_uid="test-user")
    assert [row.session_id for row in rows] == ["run-1"]
