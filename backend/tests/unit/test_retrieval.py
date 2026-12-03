from app.contracts import ResearchRequest
from app.retrieval.service import (
    EvidenceChunker,
    RetrievalService,
    SearchHit,
    canonical_url,
    normalize_hits,
)


def test_chunk_boundaries_overlap_and_provenance():
    source = normalize_hits([SearchHit("https://example.com/a", "Example")])[0]
    source.content = "abcdefghij" * 10
    chunks = EvidenceChunker(size=30, overlap=10).chunk(source, "run-1", "branch-a")
    assert [item.chunk_index for item in chunks] == [0, 1, 2, 3, 4]
    assert chunks[0].text[-10:] == chunks[1].text[:10]
    assert all(item.source_id == source.source_id for item in chunks)
    assert all(
        item.run_id == "run-1" and item.branch_id == "branch-a" for item in chunks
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
        ResearchRequest(topic="a topic"), "run-1"
    )
    assert len(sources) == 2
    assert len(evidence) == 1
    assert any("Primary search failed" in warning for warning in warnings)
    assert any("Could not retrieve" in warning for warning in warnings)


def test_chunker_caps_chunks_per_source():
    source = normalize_hits([SearchHit("https://example.com/long", "Long")])[0]
    source.content = "word " * 4000  # 20k chars -> ~29 chunks uncapped
    capped = EvidenceChunker(max_chunks=10).chunk(source, "run-1")
    assert [item.chunk_index for item in capped] == list(range(10))
    assert len(EvidenceChunker().chunk(source, "run-1")) > 10


def test_retrieval_service_uses_configured_chunk_cap(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "max_chunks_per_source", 3)
    service = RetrievalService(primary=None, fallback=None)
    assert service.chunker.max_chunks == 3


def test_depth_budgets_are_distinct():
    from app.core.research_budget import budget_for_depth

    shallow, medium, deep = (budget_for_depth(x) for x in ("shallow", "medium", "deep"))
    assert shallow.sources < medium.sources < deep.sources
    assert shallow.passages < medium.passages < deep.passages
    assert shallow.retrieval_top_k < medium.retrieval_top_k < deep.retrieval_top_k


def test_domain_and_known_date_constraints_filter_results_and_focus_query(monkeypatch):
    from app.retrieval.service import RetrievalService

    captured = []

    class Primary:
        supports_domain_filter = False

        def search(self, query, request):
            captured.append(query)
            return [
                SearchHit("https://arxiv.org/paper", "paper", "", "2025-04-01"),
                SearchHit("https://www.arxiv.org/other", "subdomain", "", "2025-04-01"),
                SearchHit("https://example.org/outside", "outside", "", "2025-04-01"),
                SearchHit("https://arxiv.org/unknown", "unknown", ""),
            ]

    class Fallback:
        def search(self, query, request):
            return []

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, url):
            class Response:
                text = "<p>Evidence passage with enough readable text for the test.</p>"

                def raise_for_status(self):
                    pass

            return Response()

    monkeypatch.setattr("app.retrieval.service.httpx.Client", Client)
    service = RetrievalService(Primary(), Fallback())
    request = ResearchRequest(
        topic="retrieval research",
        constraints={
            "domains": ["arxiv.org"],
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
            "aspects": ["latency"],
        },
    )
    sources, _, _ = service.retrieve(
        request, "run", research_focus=["critic asks for evaluation"]
    )
    assert len(sources) == 2
    assert all("arxiv.org" in str(source.url) for source in sources)
    assert "site:arxiv.org" in captured[0]
    assert "critic asks for evaluation" in captured[0]
    assert service.last_metadata["unknown_date_excluded"] == 1
    assert service.last_metadata["domain_excluded"] == 1
