from app.contracts import ResearchRequest
from app.retrieval.providers import TavilyProvider


def test_tavily_receives_domain_and_date_scope(monkeypatch):
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "results": [
                    {"url": "https://arxiv.org/x", "published_date": "2025-02-01"}
                ]
            }

    def post(url, json, timeout):
        captured.update(json)
        return Response()

    monkeypatch.setattr("app.retrieval.providers.httpx.post", post)
    provider = TavilyProvider(api_key="test-key")
    hits = provider.search(
        "topic",
        ResearchRequest(
            topic="topic",
            depth="deep",
            constraints={
                "domains": ["arxiv.org"],
                "start_date": "2025-01-01",
                "end_date": "2025-12-31",
            },
        ),
    )
    assert captured["max_results"] == 8
    assert captured["include_domains"] == ["arxiv.org"]
    assert captured["include_domains_mode"] == "restrict"
    assert captured["start_date"] == "2025-01-01"
    assert captured["end_date"] == "2025-12-31"
    assert captured["include_published_date"] is True
    assert captured["filter_by_published_date"] is True
    assert hits[0].published_date == "2025-02-01"
