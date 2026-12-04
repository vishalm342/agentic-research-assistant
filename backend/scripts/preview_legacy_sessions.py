"""Read-only preview of session ownership and vector coverage.

Lists every research session with its owner (or "UNOWNED"), whether the
one-time legacy claim would take it, and how many of its passages are indexed
in the active Chroma collection. Writes nothing. Run from the repository root:

    .venv/bin/python backend/scripts/preview_legacy_sessions.py
"""

from __future__ import annotations

import asyncio
import collections
import sys
from datetime import timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import settings  # noqa: E402
from app.persistence.repository import LEGACY_CLAIM_ID, _is_legacy  # noqa: E402
from app.retrieval.chroma import versioned_collection_name  # noqa: E402


def _vector_counts() -> dict[str, int]:
    try:
        import chromadb
        from chromadb.config import Settings

        client = chromadb.PersistentClient(
            path=settings.chroma_path, settings=Settings(anonymized_telemetry=False)
        )
        name = versioned_collection_name(
            settings.chroma_collection,
            settings.embedding_provider,
            settings.embedding_model,
            settings.embedding_dimensions,
        )
        collection = client.get_collection(name)
        rows = collection.get(include=["metadatas"])
        return collections.Counter(
            (m or {}).get("run_id") for m in rows.get("metadatas") or []
        )
    except Exception as exc:  # preview only
        print(f"(Chroma not readable: {exc})")
        return {}


async def main() -> int:
    from motor.motor_asyncio import AsyncIOMotorClient

    if not settings.mongodb_uri or not settings.mongodb_database:
        print("MongoDB is not configured")
        return 1
    client = AsyncIOMotorClient(settings.mongodb_uri, serverSelectionTimeoutMS=8000)
    database = client[settings.mongodb_database]
    cutoff = settings.legacy_claim_before
    if cutoff is not None and cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    vectors = _vector_counts()
    marker = await database["arbor_migrations"].find_one({"_id": LEGACY_CLAIM_ID})
    print(f"Database: {settings.mongodb_database}.research_sessions")
    print(f"Claim owner email configured: {bool(settings.legacy_owner_email)}")
    print(f"Claim cutoff: {cutoff.isoformat() if cutoff else 'not set'}")
    print(
        "Claim marker: "
        + (
            f"{marker.get('status')} ({len(marker.get('session_ids', []))} sessions)"
            if marker
            else "none (no claim has run)"
        )
    )
    print()
    print("created_at            status     owner         claim  evidence  vectors  id")
    totals = collections.Counter()
    async for doc in database["research_sessions"].find({}).sort("created_at", 1):
        owner = doc.get("owner_uid")
        claimable = cutoff is not None and _is_legacy(doc, cutoff)
        evidence = len(doc.get("evidence") or [])
        indexed = vectors.get(doc["_id"], 0)
        totals["sessions"] += 1
        totals["unowned"] += owner is None
        totals["claimable"] += claimable
        print(
            f"{str(doc.get('created_at'))[:19]:<21} {doc.get('status', ''):<10} "
            f"{(owner[:10] + '…') if owner else 'UNOWNED':<13} "
            f"{'yes' if claimable else '-':<6} {evidence:<9} {indexed:<8} {doc['_id']}"
        )
    print()
    print(dict(totals))
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
