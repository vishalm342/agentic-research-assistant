"""LLM provider configuration: .env loading, Groq base URL, missing values."""

import json

import pytest

from app.core.config import Settings
from app.services import model as model_module
from app.services.model import ConfigurationError, OpenAICompatibleModel

GROQ = "https://api.groq.com/openai/v1"
LLM_VARS = ("ARBOR_LLM_MODEL", "ARBOR_LLM_API_KEY", "ARBOR_LLM_BASE_URL")


@pytest.fixture
def clean_env(monkeypatch):
    for name in (*LLM_VARS, "LLM_MODEL", "LLM_API_KEY", "LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


def test_llm_settings_are_read_from_env_file(tmp_path, clean_env):
    # Regression: values only present in .env were invisible to os.getenv.
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"ARBOR_LLM_BASE_URL={GROQ}\n"
        "ARBOR_LLM_MODEL=test-groq-model\n"
        "ARBOR_LLM_API_KEY=test-placeholder\n"
    )
    loaded = Settings(_env_file=env_file)
    assert loaded.llm_base_url == GROQ
    assert loaded.llm_model == "test-groq-model"
    assert loaded.llm_api_key == "test-placeholder"


def test_llm_settings_default_to_unconfigured(tmp_path, clean_env):
    loaded = Settings(_env_file=tmp_path / "missing.env")
    assert loaded.llm_model is None and loaded.llm_api_key is None
    assert loaded.llm_base_url == "https://api.openai.com/v1"


def test_model_requires_model_and_key(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "llm_model", None)
    monkeypatch.setattr(settings, "llm_api_key", None)
    with pytest.raises(ConfigurationError):
        OpenAICompatibleModel(base_url=GROQ, model="test-groq-model")
    with pytest.raises(ConfigurationError):
        OpenAICompatibleModel(base_url=GROQ, api_key="test-placeholder")


def test_groq_base_url_targets_openai_compatible_chat_endpoint(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            content = {
                "decision": "accept",
                "evidence_coverage": 0.5,
                "source_quality": 0.5,
            }
            return {"choices": [{"message": {"content": json.dumps(content)}}]}

    def fake_post(url, headers, json, timeout):
        captured.update(url=url, headers=headers, body=json)
        return FakeResponse()

    import httpx

    monkeypatch.setattr(httpx, "post", fake_post)
    llm = OpenAICompatibleModel(
        base_url=GROQ + "/", model="test-groq-model", api_key="test-placeholder"
    )
    result = llm.critique(model_module.ResearchRequest(topic="groq config"), [], [])
    assert result.decision == "accept"
    assert captured["url"] == f"{GROQ}/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-placeholder"
    assert captured["body"]["model"] == "test-groq-model"
    assert captured["body"]["response_format"] == {"type": "json_object"}
