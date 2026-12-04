"""Repository boundary for research-session persistence."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Protocol

from pydantic import TypeAdapter

from app.persistence.models import ResearchSession, SessionStatus

# Matches how ResearchSession.as_mongo() serializes datetimes.
_JSON_DATETIME = TypeAdapter(datetime)


def _now_json() -> str:
    return _JSON_DATETIME.dump_python(datetime.now(timezone.utc), mode="json")


class PersistenceError(RuntimeError):
    """Base error intentionally safe to expose without connection details."""


class PersistenceUnavailable(PersistenceError):
    pass


class SessionNotFound(PersistenceError):
    pass


LEGACY_CLAIM_ID = "legacy_session_claim_v1"


@dataclass
class LegacyClaimResult:
    status: Literal["claimed", "already_claimed", "owned_by_another_account"]
    session_ids: list[str] = field(default_factory=list)


def _is_legacy(document: dict, before: datetime) -> bool:
    """Unowned and created before the cutoff."""
    if document.get("owner_uid") is not None:
        return False
    try:
        created = _JSON_DATETIME.validate_python(document.get("created_at"))
    except Exception:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created < before


class SessionRepository(Protocol):
    async def ping(self) -> None: ...

    async def create(self, session: ResearchSession) -> ResearchSession: ...

    async def update(self, session: ResearchSession) -> ResearchSession: ...

    async def get(self, session_id: str) -> ResearchSession | None: ...

    async def list(
        self, limit: int, offset: int, owner_uid: str
    ) -> list[ResearchSession]: ...

    async def claim_legacy(self, uid: str, before: datetime) -> LegacyClaimResult:
        """Give unowned sessions created before ``before`` to ``uid``, once.

        The first successful claimant is recorded; later calls by the same uid
        are no-ops and calls by any other uid never claim anything.
        """
        ...

    async def transition_status(
        self, session_id: str, expected: SessionStatus, new: SessionStatus
    ) -> bool:
        """Atomically set ``new`` only if the stored status is ``expected``."""
        ...

    async def set_title(self, session_id: str, title: str | None) -> bool:
        """Rename a session; ``update`` never overwrites the title."""
        ...

    async def delete(self, session_id: str) -> bool: ...

    async def mark_interrupted(self) -> int:
        """Repair sessions orphaned by a process restart; returns the count."""
        ...

    async def close(self) -> None: ...


INTERRUPTED_ERROR = "Interrupted: the server restarted before this run finished"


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

    async def list(
        self, limit: int, offset: int, owner_uid: str
    ) -> list[ResearchSession]:
        raise PersistenceUnavailable(self.reason)

    async def claim_legacy(self, uid: str, before: datetime) -> LegacyClaimResult:
        raise PersistenceUnavailable(self.reason)

    async def transition_status(
        self, session_id: str, expected: SessionStatus, new: SessionStatus
    ) -> bool:
        raise PersistenceUnavailable(self.reason)

    async def set_title(self, session_id: str, title: str | None) -> bool:
        raise PersistenceUnavailable(self.reason)

    async def delete(self, session_id: str) -> bool:
        raise PersistenceUnavailable(self.reason)

    async def mark_interrupted(self) -> int:
        raise PersistenceUnavailable(self.reason)

    async def close(self) -> None:
        return None


class InMemorySessionRepository:
    """Deterministic repository used by unit tests and local adapter tests."""

    def __init__(self) -> None:
        self._sessions: dict[str, ResearchSession] = {}
        self._legacy_claim: dict | None = None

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
        stored = ResearchSession.model_validate(session.model_dump())
        previous = self._sessions[session.session_id]
        stored.title = previous.title
        stored.owner_uid = previous.owner_uid  # ownership never changes here
        self._sessions[session.session_id] = stored
        session.title = stored.title
        session.owner_uid = stored.owner_uid
        return await self.get(session.session_id)  # type: ignore[return-value]

    async def get(self, session_id: str) -> ResearchSession | None:
        session = self._sessions.get(session_id)
        return ResearchSession.model_validate(session.model_dump()) if session else None

    async def list(
        self, limit: int, offset: int, owner_uid: str
    ) -> list[ResearchSession]:
        ordered = sorted(
            (s for s in self._sessions.values() if s.owner_uid == owner_uid),
            key=lambda item: item.updated_at,
            reverse=True,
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

    async def set_title(self, session_id: str, title: str | None) -> bool:
        session = self._sessions.get(session_id)
        if session is None:
            return False
        self._sessions[session_id] = session.model_copy(
            update={"title": title, "updated_at": datetime.now(timezone.utc)}
        )
        return True

    async def delete(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None

    async def claim_legacy(self, uid: str, before: datetime) -> LegacyClaimResult:
        if self._legacy_claim is None:
            self._legacy_claim = {"uid": uid, "status": "started"}
        marker = self._legacy_claim
        if marker["uid"] != uid:
            return LegacyClaimResult("owned_by_another_account")
        if marker["status"] == "completed":
            return LegacyClaimResult("already_claimed", list(marker["session_ids"]))
        if "session_ids" not in marker:
            marker["session_ids"] = [
                sid
                for sid, s in self._sessions.items()
                if _is_legacy(s.model_dump(mode="json"), before)
            ]
        for sid in marker["session_ids"]:
            session = self._sessions.get(sid)
            if session is not None and session.owner_uid is None:
                # Only the owner changes: contents and timestamps are untouched.
                self._sessions[sid] = session.model_copy(update={"owner_uid": uid})
        marker["status"] = "completed"
        return LegacyClaimResult("claimed", list(marker["session_ids"]))

    async def mark_interrupted(self) -> int:
        count = 0
        now = datetime.now(timezone.utc)
        for session_id, session in list(self._sessions.items()):
            if session.status in ("created", "running"):
                update = {"status": "failed", "errors": [INTERRUPTED_ERROR]}
            elif session.status == "expanding":
                update = {"status": "completed"}  # the previous tree is intact
            else:
                continue
            self._sessions[session_id] = session.model_copy(
                update={**update, "updated_at": now}
            )
            count += 1
        return count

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
        self.migrations = client[database]["arbor_migrations"]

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
            document.pop("title", None)  # owned by set_title (rename)
            document.pop("owner_uid", None)  # set at creation or by claim_legacy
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

    async def list(
        self, limit: int, offset: int, owner_uid: str
    ) -> list[ResearchSession]:
        try:
            cursor = (
                self.collection.find({"owner_uid": owner_uid})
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

    async def set_title(self, session_id: str, title: str | None) -> bool:
        try:
            result = await self.collection.update_one(
                {"_id": session_id},
                {"$set": {"title": title, "updated_at": _now_json()}},
            )
            return result.matched_count == 1
        except Exception as exc:
            raise PersistenceUnavailable("Could not rename research session") from exc

    async def delete(self, session_id: str) -> bool:
        try:
            result = await self.collection.delete_one({"_id": session_id})
            return result.deleted_count == 1
        except Exception as exc:
            raise PersistenceUnavailable("Could not delete research session") from exc

    async def claim_legacy(self, uid: str, before: datetime) -> LegacyClaimResult:
        """Retry-safe: the marker pins the claimant and the exact session ids
        before any session changes, so a retry finishes the same set."""
        try:
            marker = await self.migrations.find_one({"_id": LEGACY_CLAIM_ID})
            if marker is None:
                try:
                    await self.migrations.insert_one(
                        {
                            "_id": LEGACY_CLAIM_ID,
                            "uid": uid,
                            "status": "started",
                            "started_at": _now_json(),
                        }
                    )
                except Exception as exc:
                    if "duplicate" not in str(exc).lower():
                        raise
                marker = await self.migrations.find_one({"_id": LEGACY_CLAIM_ID})
            if marker["uid"] != uid:
                return LegacyClaimResult("owned_by_another_account")
            if marker.get("status") == "completed":
                return LegacyClaimResult(
                    "already_claimed", list(marker.get("session_ids", []))
                )
            ids = marker.get("session_ids")
            if ids is None:
                ids = [
                    document["_id"]
                    async for document in self.collection.find(
                        {"owner_uid": None}, {"owner_uid": 1, "created_at": 1}
                    )
                    if _is_legacy(document, before)
                ]
                await self.migrations.update_one(
                    {"_id": LEGACY_CLAIM_ID, "uid": uid},
                    {"$set": {"session_ids": ids, "cutoff": before.isoformat()}},
                )
            if ids:
                # Only owner_uid is written; contents and timestamps are kept.
                await self.collection.update_many(
                    {"_id": {"$in": ids}, "owner_uid": None},
                    {"$set": {"owner_uid": uid}},
                )
            await self.migrations.update_one(
                {"_id": LEGACY_CLAIM_ID, "uid": uid},
                {"$set": {"status": "completed", "completed_at": _now_json()}},
            )
            return LegacyClaimResult("claimed", list(ids))
        except Exception as exc:
            raise PersistenceUnavailable("Could not claim legacy sessions") from exc

    async def mark_interrupted(self) -> int:
        try:
            now = _now_json()
            failed = await self.collection.update_many(
                {"status": {"$in": ["created", "running"]}},
                {
                    "$set": {
                        "status": "failed",
                        "errors": [INTERRUPTED_ERROR],
                        "updated_at": now,
                    }
                },
            )
            released = await self.collection.update_many(
                {"status": "expanding"},
                {"$set": {"status": "completed", "updated_at": now}},
            )
            return failed.modified_count + released.modified_count
        except Exception as exc:
            raise PersistenceUnavailable(
                "Could not repair interrupted sessions"
            ) from exc

    async def close(self) -> None:
        self.client.close()
