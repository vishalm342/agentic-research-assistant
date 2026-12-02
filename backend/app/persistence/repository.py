"""Repository boundary for research-session persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Protocol

from pydantic import TypeAdapter

from app.persistence.models import ResearchSession, SessionStatus

# Matches how ResearchSession.as_mongo() serializes datetimes.
_JSON_DATETIME = TypeAdapter(datetime)


class PersistenceError(RuntimeError):
    """Base error intentionally safe to expose without connection details."""


class PersistenceUnavailable(PersistenceError):
    pass


class SessionNotFound(PersistenceError):
    pass


class SessionRepository(Protocol):
    async def ping(self) -> None: ...

    async def create(self, session: ResearchSession) -> ResearchSession: ...

    async def update(self, session: ResearchSession) -> ResearchSession: ...

    async def get(self, session_id: str) -> ResearchSession | None: ...

    async def list(self, limit: int, offset: int) -> list[ResearchSession]: ...

    async def transition_status(
        self, session_id: str, expected: SessionStatus, new: SessionStatus
    ) -> bool:
        """Atomically set ``new`` only if the stored status is ``expected``."""
        ...

    async def close(self) -> None: ...


class UnavailableSessionRepository:
    def __init__(self, reason: str = "MongoDB persistence is not configured") -> None:
        self.reason = reason

    async def ping(self) -> None:
        raise PersistenceUnavailable(self.reason)

    async def create(self, session: ResearchSession) -> ResearchSession:
        raise PersistenceUnavailable(self.reason)

    async def update(self, session: ResearchSession) -> ResearchSession:
        raise PersistenceUnavailable(self.reason)

    async def get(self, session_id: str) -> ResearchSession | None:
        raise PersistenceUnavailable(self.reason)

    async def list(self, limit: int, offset: int) -> list[ResearchSession]:
        raise PersistenceUnavailable(self.reason)

    async def transition_status(
        self, session_id: str, expected: SessionStatus, new: SessionStatus
    ) -> bool:
        raise PersistenceUnavailable(self.reason)

    async def close(self) -> None:
        return None


class InMemorySessionRepository:
    """Deterministic repository used by unit tests and local adapter tests."""

    def __init__(self) -> None:
        self._sessions: dict[str, ResearchSession] = {}

    async def ping(self) -> None:
        return None

    async def create(self, session: ResearchSession) -> ResearchSession:
        if session.session_id in self._sessions:
            raise PersistenceError("Research session already exists")
        self._sessions[session.session_id] = ResearchSession.model_validate(
            session.model_dump()
        )
        return await self.get(session.session_id)  # type: ignore[return-value]

    async def update(self, session: ResearchSession) -> ResearchSession:
        if session.session_id not in self._sessions:
            raise SessionNotFound("Research session was not found")
        session.updated_at = datetime.now(timezone.utc)
        self._sessions[session.session_id] = ResearchSession.model_validate(
            session.model_dump()
        )
        return await self.get(session.session_id)  # type: ignore[return-value]

    async def get(self, session_id: str) -> ResearchSession | None:
        session = self._sessions.get(session_id)
        return ResearchSession.model_validate(session.model_dump()) if session else None

    async def list(self, limit: int, offset: int) -> list[ResearchSession]:
        ordered = sorted(
            self._sessions.values(), key=lambda item: item.updated_at, reverse=True
        )
        return [
            ResearchSession.model_validate(item.model_dump())
            for item in ordered[offset : offset + limit]
        ]

    async def transition_status(
        self, session_id: str, expected: SessionStatus, new: SessionStatus
    ) -> bool:
        session = self._sessions.get(session_id)
        if session is None or session.status != expected:
            return False
        self._sessions[session_id] = session.model_copy(
            update={"status": new, "updated_at": datetime.now(timezone.utc)}
        )
        return True

    async def close(self) -> None:
        return None


class MongoResearchSessionRepository:
    """Async MongoDB repository using one document per research session."""

    def __init__(
        self,
        uri: str,
        database: str,
        collection_name: str = "research_sessions",
        client: Any | None = None,
    ) -> None:
        if not uri or not database:
            raise PersistenceUnavailable("MongoDB persistence is not configured")
        if client is None:
            try:
                from motor.motor_asyncio import AsyncIOMotorClient
            except ImportError as exc:
                raise PersistenceUnavailable("MongoDB driver is not installed") from exc
            client = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=3000)
        self.client = client
        self.collection = client[database][collection_name]

    async def ping(self) -> None:
        try:
            await self.client.admin.command("ping")
        except Exception as exc:
            raise PersistenceUnavailable("MongoDB is unavailable") from exc

    async def create(self, session: ResearchSession) -> ResearchSession:
        try:
            document = session.as_mongo()
            document["_id"] = session.session_id
            await self.collection.insert_one(document)
            return session
        except Exception as exc:
            if "duplicate" in str(exc).lower():
                raise PersistenceError("Research session already exists") from exc
            raise PersistenceUnavailable("Could not create research session") from exc

    async def update(self, session: ResearchSession) -> ResearchSession:
        try:
            document = session.as_mongo()
            document.pop("session_id", None)
            result = await self.collection.update_one(
                {"_id": session.session_id}, {"$set": document}, upsert=False
            )
            if result.matched_count != 1:
                raise SessionNotFound("Research session was not found")
            return session
        except SessionNotFound:
            raise
        except Exception as exc:
            raise PersistenceUnavailable("Could not update research session") from exc

    async def get(self, session_id: str) -> ResearchSession | None:
        try:
            document = await self.collection.find_one({"_id": session_id})
            if document is None:
                return None
            document.pop("_id", None)
            return ResearchSession.model_validate(document)
        except Exception as exc:
            raise PersistenceUnavailable("Could not retrieve research session") from exc

    async def list(self, limit: int, offset: int) -> list[ResearchSession]:
        try:
            cursor = (
                self.collection.find({})
                .sort("updated_at", -1)
                .skip(offset)
                .limit(limit)
            )
            result = []
            async for document in cursor:
                document.pop("_id", None)
                result.append(ResearchSession.model_validate(document))
            return result
        except Exception as exc:
            raise PersistenceUnavailable("Could not list research sessions") from exc

    async def transition_status(
        self, session_id: str, expected: SessionStatus, new: SessionStatus
    ) -> bool:
        try:
            result = await self.collection.update_one(
                {"_id": session_id, "status": expected},
                {
                    "$set": {
                        "status": new,
                        "updated_at": _JSON_DATETIME.dump_python(
                            datetime.now(timezone.utc), mode="json"
                        ),
                    }
                },
            )
            return result.modified_count == 1
        except Exception as exc:
            raise PersistenceUnavailable("Could not update session status") from exc

    async def close(self) -> None:
        self.client.close()
