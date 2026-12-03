"""Re-embed legacy Chroma documents into the active Voyage collection.

This command is explicit and non-destructive. It copies chunk IDs, documents,
and metadata to a model-versioned collection, leaving the source collection
untouched. Run it from the repository root after configuring Voyage in .env.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import settings  # noqa: E402
from app.retrieval.chroma import (  # noqa: E402
    ChromaEvidenceIndex,
    content_hash,
    versioned_collection_name,
)
from app.retrieval.embeddings import VoyageEmbeddingProvider  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-collection",
        default=settings.chroma_collection,
        help="Existing collection containing source chunk text and metadata",
    )
    args = parser.parse_args()

    try:
        import chromadb
    except ImportError as exc:
        parser.error(f"Chroma is not installed: {exc}")

    provider = VoyageEmbeddingProvider()
    target_name = versioned_collection_name(
        settings.chroma_collection,
        settings.embedding_provider,
        settings.embedding_model,
        settings.embedding_dimensions,
    )
    if args.source_collection == target_name:
        parser.error("Source collection is already the active Voyage collection")

    client = chromadb.PersistentClient(path=settings.chroma_path)
    source = client.get_collection(name=args.source_collection)
    target = ChromaEvidenceIndex(
        provider,
        path=settings.chroma_path,
        collection_name=target_name,
    ).collection
    source_count = source.count()
    batch_size = settings.embedding_batch_size

    for offset in range(0, source_count, 128):
        page = source.get(
            limit=128,
            offset=offset,
            include=["documents", "metadatas"],
        )
        ids = page.get("ids") or []
        documents = page.get("documents") or []
        metadatas = page.get("metadatas") or []
        if not (len(ids) == len(documents) == len(metadatas)):
            raise RuntimeError("Legacy collection returned incomplete chunk records")
        if any(not document for document in documents):
            raise RuntimeError("Legacy collection contains a chunk without stored text")

        for start in range(0, len(ids), batch_size):
            batch_ids = ids[start : start + batch_size]
            batch_documents = documents[start : start + batch_size]
            batch_metadata = metadatas[start : start + batch_size]
            vectors = provider.embed_texts(batch_documents, input_type="document")
            model_key = (
                f"{provider.provider}|{provider.model}|{provider.dimensions}"
            )
            target_metadata = [
                {
                    **(metadata or {}),
                    "content_hash": content_hash(model_key, document),
                }
                for metadata, document in zip(batch_metadata, batch_documents)
            ]
            target.upsert(
                ids=batch_ids,
                embeddings=vectors,
                documents=batch_documents,
                metadatas=target_metadata,
            )
            completed = offset + min(start + len(batch_ids), len(ids))
            print(f"Re-embedded {completed}/{source_count} chunks")

    print(
        f"Migration finished: {source_count} source chunks copied to "
        f"{target_name}; source collection '{args.source_collection}' retained."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
