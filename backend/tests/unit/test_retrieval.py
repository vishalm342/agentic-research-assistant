from app.contracts import ResearchRequest
from app.retrieval.service import (
    RetrievalService,
    SearchHit,
    canonical_url,
    normalize_hits,
)


def test_url_normalization_and_deduplication():
    records = normalize_hits(
        [
            SearchHit("HTTPS://Example.com/a#part", "first"),
            SearchHit("https://example.com/a", "duplicate"),
        ]
    )
    assert len(records) == 1
    assert canonical_url("HTTPS://Example.com/a#part") == "https://example.com/a"


def test_search_fallback_and_scrape_failure(monkeypatch):
    class Primary:
        def search(self, query, request):
            raise RuntimeError("down")

    class Fallback:
        def search(self, query, request):
            return [
                SearchHit("https://example.com/ok", "ok"),
                SearchHit("https://example.com/bad", "bad"),
            ]

    class Response:
        def __init__(self, url):
            self.url = url
            self.text = (
                "<html><p>"
                + ("usable evidence text " * 10 if url.endswith("ok") else "")
                + "</p></html>"
            )

        def raise_for_status(self):
            if self.url.endswith("bad"):
                raise RuntimeError("blocked")

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, url):
            return Response(str(url))

    monkeypatch.setattr("app.retrieval.service.httpx.Client", Client)
    sources, evidence, warnings = RetrievalService(Primary(), Fallback()).retrieve(
        ResearchRequest(topic="a topic")
    )
    assert len(sources) == 2
    assert len(evidence) == 1
    assert any("Primary search failed" in warning for warning in warnings)
    assert any("Could not retrieve" in warning for warning in warnings)
