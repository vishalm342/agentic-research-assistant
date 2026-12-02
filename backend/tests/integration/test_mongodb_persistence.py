import os

import pytest

from app.contracts import ResearchRequest
from app.persistence.models import ResearchSession
from app.persistence.repository import MongoResearchSessionRepository

MONGODB_URI = os.getenv("ARBOR_TEST_MONGODB_URI")

pytestmark = pytest.mark.skipif(
    not MONGODB_URI,
    reason="Set ARBOR_TEST_MONGODB_URI to run MongoDB integration tests",
)


@pytest.mark.asyncio
async def test_mongodb_session_round_trip():
    if not MONGODB_URI:
        pytest.skip("MongoDB integration URI not configured")
    repository = MongoResearchSessionRepository(
        MONGODB_URI,
        os.getenv("ARBOR_TEST_MONGODB_DATABASE", "arbor_test"),
        collection_name="research_sessions_task04",
    )
    await repository.ping()
    session = ResearchSession(
        session_id="task04-integration-run",
        request=ResearchRequest(topic="MongoDB persistence"),
    )
    await repository.collection.delete_one({"_id": session.session_id})
    await repository.create(session)
    stored = await repository.get(session.session_id)
    assert stored is not None
    assert stored.request.topic == session.request.topic
    await repository.collection.delete_one({"_id": session.session_id})
    await repository.close()
