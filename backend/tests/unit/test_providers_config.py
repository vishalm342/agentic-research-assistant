"""Tavily search key resolution: .env loading and missing-key failure."""

import pytest

from app.contracts import ResearchRequest
from app.core.config import Settings
from app.retrieval import providers
from app.retrieval.service import SearchError


def test_tavily_key_is_read_from_env_file(tmp_path, monkeypatch):
    # Regression: a key only present in .env was invisible to os.getenv.
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("ARBOR_TAVILY_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("TAVILY_API_KEY=test-placeholder\n")
    assert Settings(_env_file=env_file).tavily_api_key == "test-placeholder"


def test_tavily_provider_uses_settings_key(monkeypatch):
    monkeypatch.setattr(providers.settings, "tavily_api_key", "test-placeholder")
    assert providers.TavilyProvider().api_key == "test-placeholder"


def test_tavily_provider_without_key_raises_search_error(monkeypatch):
    monkeypatch.setattr(providers.settings, "tavily_api_key", None)
    with pytest.raises(SearchError, match="TAVILY_API_KEY is not configured"):
        providers.TavilyProvider().search("query", ResearchRequest(topic="topic"))
