"""Search, fetch, extraction, normalization, and fallback behaviour."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urldefrag, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from app.contracts import EvidenceChunk, ResearchRequest, SourceRecord


class SearchError(RuntimeError):
    pass


@dataclass
class SearchHit:
    url: str
    title: str
    snippet: str = ""


class SearchProvider(Protocol):
    def search(self, query: str, request: ResearchRequest) -> list[SearchHit]: ...


class Retriever(Protocol):
    def retrieve(
        self, request: ResearchRequest, run_id: str, branch_id: str | None = None
    ) -> tuple[list[SourceRecord], list[EvidenceChunk], list[str]]: ...


class EvidenceChunker:
    """Deterministically split source content while retaining provenance."""

    def __init__(self, size: int = 800, overlap: int = 120) -> None:
        if size <= 0 or overlap < 0 or overlap >= size:
            raise ValueError(
                "chunk size must be positive and overlap smaller than size"
            )
        self.size, self.overlap = size, overlap

    def chunk(
        self, source: SourceRecord, run_id: str, branch_id: str | None = None
    ) -> list[EvidenceChunk]:
        text = source.content.strip()
        if not text:
            return []
        step = self.size - self.overlap
        chunks = []
        for index, start in enumerate(range(0, len(text), step)):
            chunk_text = text[start : start + self.size]
            if len(chunk_text) < 20:
                break
            chunks.append(
                EvidenceChunk(
                    evidence_id=f"{source.source_id}:chunk:{index}",
                    source_id=source.source_id,
                    source_url=source.url,
                    source_title=source.title,
                    chunk_index=index,
                    run_id=run_id,
                    branch_id=branch_id,
                    text=chunk_text,
                    locator=f"characters {start}-{start + len(chunk_text)}",
                )
            )
        return chunks


def canonical_url(url: str) -> str:
    parts = urlsplit(urldefrag(url)[0])
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.rstrip("/"),
            parts.query,
            "",
        )
    )


def normalize_hits(hits: list[SearchHit]) -> list[SourceRecord]:
    records: dict[str, SourceRecord] = {}
    for hit in hits:
        url = canonical_url(hit.url)
        if not url.startswith(("http://", "https://")):
            continue
        source_id = (
            "src_" + hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest()[:12]
        )
        records.setdefault(
            source_id,
            SourceRecord(
                source_id=source_id,
                url=url,
                title=hit.title or url,
                snippet=hit.snippet,
            ),
        )
    return list(records.values())


def extract_text(html: str, limit: int = 12000) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(" ").split())[:limit]


class RetrievalService:
    def __init__(
        self,
        primary: SearchProvider,
        fallback: SearchProvider,
        timeout: float = 10.0,
        chunker: EvidenceChunker | None = None,
    ) -> None:
        self.primary, self.fallback, self.timeout = primary, fallback, timeout
        self.chunker = chunker or EvidenceChunker()

    def retrieve(
        self, request: ResearchRequest, run_id: str, branch_id: str | None = None
    ) -> tuple[list[SourceRecord], list[EvidenceChunk], list[str]]:
        query = request.topic + (
            " " + " ".join(request.constraints.aspects)
            if request.constraints.aspects
            else ""
        )
        warnings: list[str] = []
        try:
            hits = self.primary.search(query, request)
        except Exception as exc:
            warnings.append(f"Primary search failed: {exc}")
            hits = []
        if not hits:
            try:
                hits = self.fallback.search(query, request)
            except Exception as exc:
                raise SearchError(f"Search providers failed: {exc}") from exc
        sources = normalize_hits(hits)
        evidence: list[EvidenceChunk] = []
        with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
            for source in sources:
                try:
                    response = client.get(str(source.url))
                    response.raise_for_status()
                    text = extract_text(response.text)
                    if len(text) < 20:
                        warnings.append(f"Sparse source content: {source.url}")
                        continue
                    source.content = text
                    evidence.extend(self.chunker.chunk(source, run_id, branch_id))
                except Exception as exc:
                    warnings.append(f"Could not retrieve {source.url}: {exc}")
        if not evidence:
            warnings.append("No usable evidence was retrieved.")
        return sources, evidence, warnings
