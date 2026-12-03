"""Search, fetch, extraction, normalization, and fallback behaviour."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from email.utils import parsedate_to_datetime
from typing import Protocol
from urllib.parse import urldefrag, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from app.contracts import EvidenceChunk, ResearchRequest, SourceRecord
from app.core.config import settings
from app.core.research_budget import budget_for_depth
from app.workflow.progress import report


class SearchError(RuntimeError):
    pass


class NoEvidenceError(RuntimeError):
    """A research run retrieved no usable evidence; its message is user-safe."""


def published_day(value: str | None) -> date | None:
    """Parse a provider publication date (ISO 8601 or RFC 1123), else None.

    Tavily returns dates such as ``Thu, 31 Aug 2023 00:00:00 GMT``; other
    providers return ISO strings such as ``2025-04-01T12:00:00Z``.
    """
    text = (value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError, IndexError):
        return None


@dataclass
class SearchHit:
    url: str
    title: str
    snippet: str = ""
    published_date: str | None = None


class SearchProvider(Protocol):
    def search(self, query: str, request: ResearchRequest) -> list[SearchHit]: ...


class Retriever(Protocol):
    def retrieve(
        self, request: ResearchRequest, run_id: str, branch_id: str | None = None
    ) -> tuple[list[SourceRecord], list[EvidenceChunk], list[str]]: ...


class EvidenceChunker:
    """Deterministically split source content while retaining provenance."""

    def __init__(
        self, size: int = 800, overlap: int = 120, max_chunks: int | None = None
    ) -> None:
        if size <= 0 or overlap < 0 or overlap >= size:
            raise ValueError(
                "chunk size must be positive and overlap smaller than size"
            )
        if max_chunks is not None and max_chunks < 1:
            raise ValueError("max_chunks must be at least 1")
        self.size, self.overlap, self.max_chunks = size, overlap, max_chunks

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
            if self.max_chunks is not None and index >= self.max_chunks:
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
                metadata={"published_date": hit.published_date}
                if hit.published_date
                else {},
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
        self.chunker = chunker or EvidenceChunker(
            max_chunks=settings.max_chunks_per_source
        )
        self.last_metadata: dict = {}

    def retrieve(
        self,
        request: ResearchRequest,
        run_id: str,
        branch_id: str | None = None,
        research_focus: list[str] | None = None,
    ) -> tuple[list[SourceRecord], list[EvidenceChunk], list[str]]:
        constraints = request.constraints
        terms = [
            request.topic,
            *constraints.aspects,
            *constraints.sources,
            *(research_focus or []),
        ]
        query = " ".join(dict.fromkeys(term.strip() for term in terms if term.strip()))
        if (
            constraints.domains
            and getattr(self.primary, "supports_domain_filter", False) is False
        ):
            query += " " + " ".join(
                f"site:{d.removeprefix('*.')}" for d in constraints.domains
            )
        warnings: list[str] = []
        provider_used = "primary"
        budget = budget_for_depth(request.depth)
        try:
            hits = self.primary.search(query, request)
        except Exception as exc:
            warnings.append(f"Primary search failed: {exc}")
            hits = []
        if not hits:
            provider_used = "fallback"
            try:
                hits = self.fallback.search(query, request)
            except Exception as exc:
                raise SearchError(f"Search providers failed: {exc}") from exc
        search_results = len(hits)
        domain_excluded = date_excluded = unknown_date_excluded = 0
        filtered_hits = []
        for hit in hits:
            host = urlsplit(hit.url).hostname or ""
            if constraints.domains and not any(
                host == domain.removeprefix("*.")
                or host.endswith("." + domain.removeprefix("*."))
                for domain in constraints.domains
            ):
                domain_excluded += 1
                continue
            if constraints.start_date or constraints.end_date:
                published = published_day(hit.published_date)
                if published is None:
                    unknown_date_excluded += 1
                    continue
                if (constraints.start_date and published < constraints.start_date) or (
                    constraints.end_date and published > constraints.end_date
                ):
                    date_excluded += 1
                    continue
            filtered_hits.append(hit)
        if constraints.sources:
            preferences = [value.casefold() for value in constraints.sources]

            def source_match_count(hit: SearchHit) -> int:
                text = " ".join((hit.title, hit.snippet, hit.url)).casefold()
                return sum(preference in text for preference in preferences)

            filtered_hits.sort(key=source_match_count, reverse=True)
        hits = filtered_hits[: budget.sources]
        sources = normalize_hits(hits)
        self.last_metadata = {
            "depth": request.depth,
            "budget": budget.__dict__,
            "provider_used": provider_used,
            "search_results": search_results,
            "domain_filter": (
                "provider_restriction_and_strict_postfilter"
                if provider_used == "primary"
                and getattr(self.primary, "supports_domain_filter", False)
                else "strict_postfilter"
            )
            if constraints.domains
            else "not_requested",
            "date_filter": (
                "provider_date_range_and_strict_known_date_postfilter"
                if provider_used == "primary"
                and getattr(self.primary, "supports_date_filter", False)
                else "strict_known_date_postfilter"
            )
            if (constraints.start_date or constraints.end_date)
            else "not_requested",
            "source_preferences": "best_effort_unverified"
            if constraints.sources
            else "not_requested",
            "domain_excluded": domain_excluded,
            "date_excluded": date_excluded,
            "unknown_date_excluded": unknown_date_excluded,
            "limitations": (
                [
                    "Source type preferences are query hints and are not "
                    "independently verified."
                ]
                if constraints.sources
                else []
            ),
        }
        if constraints.domains and domain_excluded:
            warnings.append(
                f"Excluded {domain_excluded} search result(s) outside "
                "preferred domains."
            )
        if unknown_date_excluded:
            warnings.append(
                f"Excluded {unknown_date_excluded} result(s) with no "
                "verifiable publication date."
            )
        report("search", total=len(sources))
        evidence: list[EvidenceChunk] = []
        max_chunks = min(budget.chunks_per_source, settings.max_chunks_per_source)
        chunker = EvidenceChunker(self.chunker.size, self.chunker.overlap, max_chunks)
        with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
            for done, source in enumerate(sources, start=1):
                try:
                    response = client.get(str(source.url))
                    response.raise_for_status()
                    text = extract_text(response.text)
                    if len(text) < 20:
                        warnings.append(f"Sparse source content: {source.url}")
                        continue
                    source.content = text
                    evidence.extend(
                        chunker.chunk(source, run_id, branch_id)[
                            : max(0, budget.passages - len(evidence))
                        ]
                    )
                    if len(evidence) >= budget.passages:
                        break
                except Exception as exc:
                    warnings.append(f"Could not retrieve {source.url}: {exc}")
                # Outside the try: a cancel raised here must not be swallowed.
                report("fetch", done=done, total=len(sources), passages=len(evidence))
        if not evidence:
            warnings.append("No usable evidence was retrieved.")
        return sources, evidence, warnings
