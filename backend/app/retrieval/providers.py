"""Small provider adapters; credentials and endpoints stay centralized."""

import httpx

from app.contracts import ResearchRequest
from app.core.config import settings
from app.core.research_budget import budget_for_depth
from app.retrieval.service import SearchError, SearchHit


class TavilyProvider:
    supports_domain_filter = True
    supports_date_filter = True

    def __init__(self, api_key: str | None = None) -> None:
        # Settings reads both real environment variables and the local .env.
        self.api_key = api_key or settings.tavily_api_key

    def search(self, query: str, request: ResearchRequest) -> list[SearchHit]:
        if not self.api_key:
            raise SearchError("TAVILY_API_KEY is not configured")
        constraints = request.constraints
        payload = {
            "api_key": self.api_key,
            "query": query[:400],
            "max_results": budget_for_depth(request.depth).sources,
            "search_depth": "basic",
        }
        if constraints.domains:
            payload.update(
                include_domains=[
                    domain.removeprefix("*.") for domain in constraints.domains
                ],
                include_domains_mode="restrict",
            )
        if constraints.start_date:
            payload["start_date"] = constraints.start_date.isoformat()
        if constraints.end_date:
            payload["end_date"] = constraints.end_date.isoformat()
        if constraints.start_date or constraints.end_date:
            payload["include_published_date"] = True
            payload["filter_by_published_date"] = True
        response = httpx.post(
            "https://api.tavily.com/search",
            json=payload,
            timeout=10,
        )
        response.raise_for_status()
        return [
            SearchHit(
                item["url"],
                item.get("title", item["url"]),
                item.get("content", ""),
                item.get("published_date"),
            )
            for item in response.json().get("results", [])
        ]


class DuckDuckGoProvider:
    supports_domain_filter = False
    supports_date_filter = False

    def search(self, query: str, request: ResearchRequest) -> list[SearchHit]:
        response = httpx.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": 1},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()
        hits = []
        if data.get("AbstractURL"):
            hits.append(
                SearchHit(
                    data["AbstractURL"],
                    data.get("Heading", query),
                    data.get("AbstractText", ""),
                )
            )
        for item in data.get("RelatedTopics", []):
            if item.get("FirstURL"):
                hits.append(
                    SearchHit(
                        item["FirstURL"],
                        item.get("Text", "").split(" - ")[0],
                        item.get("Text", ""),
                    )
                )
        return hits[:5]
