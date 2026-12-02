"""Small provider adapters; credentials and endpoints stay centralized."""

import httpx

from app.contracts import ResearchRequest
from app.core.config import settings
from app.retrieval.service import SearchError, SearchHit


class TavilyProvider:
    def __init__(self, api_key: str | None = None) -> None:
        # Settings reads both real environment variables and the local .env.
        self.api_key = api_key or settings.tavily_api_key

    def search(self, query: str, request: ResearchRequest) -> list[SearchHit]:
        if not self.api_key:
            raise SearchError("TAVILY_API_KEY is not configured")
        response = httpx.post(
            "https://api.tavily.com/search",
            json={"api_key": self.api_key, "query": query, "max_results": 5},
            timeout=10,
        )
        response.raise_for_status()
        return [
            SearchHit(
                item["url"], item.get("title", item["url"]), item.get("content", "")
            )
            for item in response.json().get("results", [])
        ]


class DuckDuckGoProvider:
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
