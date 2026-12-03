"""Regression tests for the live research failure after the Researcher node.

Root causes: (1) evidence with HttpUrl fields was not JSON-serializable for the
LLM request, (2) prompts gave no output schema so the model invented keys,
(3) one bad citation failed the whole run, (4) the evidence reducer collapsed
all chunks of a source into one.
"""

import json

import pytest
from pydantic import ValidationError

from app.contracts import CriticResult, EvidenceChunk, ResearchRequest, SourceRecord
from app.services import model as model_module
from app.services.model import OpenAICompatibleModel
from app.workflow.graph import run_workflow
from app.workflow.state import merge_evidence

REQ = ResearchRequest(topic="How does RAG reduce unsupported answers?")


def chunk(i: int, source: str = "s1") -> EvidenceChunk:
    return EvidenceChunk(
        evidence_id=f"{source}:chunk:{i}",
        source_id=source,
        source_url=f"https://example.com/{source}",  # HttpUrl after validation
        source_title="Example",
        chunk_index=i,
        run_id="run",
        text="Retrieval grounds answers in supplied passages, reducing errors.",
    )


VALID = {
    "findings": [
        {
            "finding_id": "f1",
            "claim": "RAG grounds generation in retrieved passages.",
            "evidence_ids": ["s1:chunk:0"],
            "source_ids": ["s1"],
            "relevance_score": 0.9,
            "confidence_score": 0.8,
        }
    ]
}


class Reply:
    def __init__(self, content: dict):
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": json.dumps(self.content)}}]}


def fake_llm(monkeypatch, replies: list[dict]):
    sent = []

    def post(url, headers, json, timeout):
        # Must be serializable exactly as httpx would send it.
        sent.append(__import__("json").loads(__import__("json").dumps(json)))
        return Reply(replies[len(sent) - 1])

    import httpx

    monkeypatch.setattr(httpx, "post", post)
    return sent


def llm() -> OpenAICompatibleModel:
    return OpenAICompatibleModel(base_url="https://llm.test/v1", model="m", api_key="k")


def test_synthesize_payload_is_json_with_schema_prompt(monkeypatch):
    sent = fake_llm(monkeypatch, [VALID])
    findings = llm().synthesize(REQ, [chunk(0), chunk(1)])
    assert [f.finding_id for f in findings] == ["f1"]
    system = sent[0]["messages"][0]["content"]
    assert '"finding_id"' in system and '"confidence_score"' in system
    evidence = json.loads(sent[0]["messages"][1]["content"])["evidence"]
    assert evidence[0] == {
        "evidence_id": "s1:chunk:0",
        "source_id": "s1",
        "source_title": "Example",
        "text": chunk(0).text,
    }


def test_invalid_shape_is_repaired_once(monkeypatch):
    wrong = {"findings": [{"statement": "x", "citations": ["s1"]}]}
    sent = fake_llm(monkeypatch, [wrong, VALID])
    assert len(llm().synthesize(REQ, [chunk(0)])) == 1
    assert len(sent) == 2
    assert (
        "did not match the required JSON schema" in sent[1]["messages"][-1]["content"]
    )


def test_repair_is_bounded(monkeypatch):
    wrong = {"findings": [{"statement": "x"}]}
    sent = fake_llm(monkeypatch, [wrong, wrong, wrong])
    with pytest.raises(ValidationError):
        llm().synthesize(REQ, [chunk(0)])
    assert len(sent) == 2


def test_critique_uses_schema(monkeypatch):
    sent = fake_llm(
        monkeypatch,
        [{"decision": "accept", "evidence_coverage": 0.9, "source_quality": 0.8}],
    )
    result = llm().critique(REQ, [], [chunk(0)])
    assert result.decision == "accept"
    assert '"evidence_coverage"' in sent[0]["messages"][0]["content"]


def test_merge_evidence_keeps_every_chunk_of_a_source():
    merged = merge_evidence([chunk(0)], [chunk(1), chunk(2), chunk(1)])
    assert [item.evidence_id for item in merged] == [
        "s1:chunk:0",
        "s1:chunk:1",
        "s1:chunk:2",
    ]


def test_bad_citations_are_dropped_not_fatal():
    class Retriever:
        def retrieve(self, request, run_id, branch_id=None):
            source = SourceRecord(
                source_id="s1", url="https://example.com/s1", title="E"
            )
            return [source], [chunk(0), chunk(1)], []

    class Index:
        def __init__(self):
            self.rows = []

        def upsert(self, chunks):
            self.rows = [c.model_copy(update={"run_id": "r"}) for c in chunks]

        def query(self, query, run_id, limit=8):
            return self.rows

    class Model:
        def synthesize(self, request, evidence):
            return [
                # Wrong source id, correct evidence: kept, sources corrected.
                {**VALID["findings"][0], "source_ids": ["made-up"]},
                # Cites nothing that was supplied: dropped.
                {**VALID["findings"][0], "finding_id": "f2", "evidence_ids": ["x"]},
            ]

        def critique(self, request, findings, evidence):
            return CriticResult(
                decision="accept", evidence_coverage=1, source_quality=1
            )

    state = run_workflow(
        ResearchRequest(topic="topic", max_refinements=0),
        Retriever(),
        Model(),
        Index(),
        run_id="r",
    )
    assert [f.finding_id for f in state["findings"]] == ["f1"]
    assert state["findings"][0].source_ids == ["s1"]
    assert any("Dropped 1 finding" in w for w in state["warnings"])
    assert len(state["evidence"]) == 2  # both chunks of s1 survive the reducer
    assert state["tree"].root.children[0].citations[0].source_id == "s1"


def test_module_exposes_prompts():
    assert "finding_id" in model_module.SYNTHESIZER_PROMPT
    assert "decision" in model_module.CRITIC_PROMPT
