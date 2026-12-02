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
        self, request: ResearchRequest
    ) -> tuple[list[SourceRecord], list[EvidenceChunk], list[str]]: ...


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
        self, primary: SearchProvider, fallback: SearchProvider, timeout: float = 10.0
    ) -> None:
        self.primary, self.fallback, self.timeout = primary, fallback, timeout

    def retrieve(
        self, request: ResearchRequest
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
                    evidence.append(
                        EvidenceChunk(
                            evidence_id=f"ev_{source.source_id}",
                            source_id=source.source_id,
                            text=text[:5000],
                        )
                    )
                except Exception as exc:
                    warnings.append(f"Could not retrieve {source.url}: {exc}")
        if not evidence:
            warnings.append("No usable evidence was retrieved.")
        return sources, evidence, warnings
