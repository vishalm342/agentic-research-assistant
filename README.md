# Arbor - Agentic Research Assistant

> **Status:** Planning / early development  
> **Challenge:** Wissen Technologies — GenAI Engineer Internship, R2 Demo Round  
> **Submission deadline:** Friday, 4 December 2026, 4:00 PM IST

An agentic research application that turns a research question into an **expandable, source-grounded hierarchical knowledge tree**. Users can choose a research depth and optional constraints, inspect the evidence behind individual findings, and request deeper research on one branch without restarting the entire investigation.

> This README describes the intended design and delivery scope. A capability is not considered implemented until it exists in the repository and has been tested. Update the status and setup instructions as the project becomes runnable.

## 1. Problem

Traditional research assistants commonly return a long, mostly linear answer. That makes it difficult to navigate a topic, identify evidence behind a particular claim, or investigate one subtopic further without repeating the entire research process.

This project aims to provide:

- A hierarchical view of a topic, subtopics, and individual findings.
- Traceable source links and citations attached to findings.
- Explicit relevance and confidence indicators, with their meaning documented.
- Iterative multi-agent research and review.
- Targeted expansion of a selected branch while preserving the existing tree.
- Progress updates and partial results while research is running.

## 2. Intended user flow

1. Enter a research topic.
2. Optionally choose depth (`shallow`, `medium`, or `deep`), preferred domains/sources, a time range, or aspects to prioritize.
3. Start research and follow progress events as retrieval and agent steps run.
4. Explore the generated knowledge tree. Each node presents a concise insight, supporting sources/citations, relevance, and confidence.
5. Select a node and request deeper research. The system researches that branch, checks the new evidence, and merges additions into the existing tree.
6. Inspect or export the structured result as JSON, as well as use the human-readable tree interface.

## 3. Proposed agent responsibilities

| Agent | Responsibility | Expected output |
|---|---|---|
| **Researcher** | Search for relevant sources, retrieve page content, and collect source metadata. | Deduplicated source records and evidence passages. |
| **Synthesizer** | Turn retrieved evidence into atomic, concise findings without losing source attribution. | Structured findings linked to evidence records. |
| **Critic** | Identify unsupported claims, weak or conflicting evidence, missing coverage, and research gaps. | Findings review, issues, and bounded requests for more research. |
| **Knowledge Organizer** | Group related findings into a coherent parent-child hierarchy. | Validated knowledge-tree nodes with stable IDs and source references. |

The graph will coordinate these responsibilities through shared state. The design should make retries bounded, preserve useful partial results, and avoid treating an LLM-generated score as an objective factual probability.

## 4. Proposed architecture

```mermaid
flowchart TD
    A[Research request + constraints] --> B[FastAPI research API]
    B --> C[LangGraph workflow]
    C --> D[Researcher]
    D --> E[Source retrieval and scraping]
    E --> F[Evidence records]
    F --> G[Synthesizer]
    G --> H[Structured findings]
    H --> I[Critic / evidence review]
    I -->|Gaps remain and budget permits| D
    I -->|Review complete| J[Knowledge Organizer]
    J --> K[Validated hierarchical tree]
    K --> L[Persistence and JSON result]
    C -. progress events .-> M[SSE stream]
    M --> N[React tree UI]
    L --> N
    N -->|Expand selected node| O[Targeted branch request]
    O --> C
```

This is a proposed logical architecture, not a claim that every box or connection is already implemented.

### Initial implementation direction

- **Orchestration:** LangGraph `StateGraph` with typed shared state, explicit nodes/edges, bounded conditional loops, and reducers where multiple node updates need to be combined.
- **Backend:** Python and FastAPI.
- **Retrieval:** Search-provider adapters, with a fallback provider; HTTP retrieval and parsing kept separate from agent prompts.
- **Structured data:** Pydantic models at API and output-validation boundaries. `TypedDict` may describe LangGraph state for static typing; it does not itself perform runtime validation.
- **Frontend:** React/Vite, reusing the existing ResearchFlow UI foundation where practical.
- **Persistence:** Reuse or adapt the existing persistence layer only after verifying its current schema and lifecycle requirements.
- **LLM access:** Provider configuration isolated behind a utility/adapter; model name, token limits, timeout, and retry policy must be explicit configuration rather than undocumented assumptions.

## 5. Knowledge-tree data contract (proposed)

A node should have a stable identity so that a selected branch can be expanded and updated without replacing unrelated branches.

```json
{
  "id": "node_retrieval_hybrid",
  "parent_id": "node_retrieval",
  "title": "Hybrid retrieval",
  "insight": "Hybrid retrieval combines lexical and semantic signals to improve candidate coverage.",
  "source_ids": ["source_01", "source_04"],
  "citations": [
    {
      "source_id": "source_01",
      "url": "https://example.com/article",
      "title": "Example source",
      "locator": "Section 2"
    }
  ],
  "relevance_score": 0.88,
  "confidence_score": 0.78,
  "score_explanation": "Relevant to the requested aspect; supported by two partially independent sources.",
  "children": []
}
```

The values above are illustrative only. The final schema must be validated, and confidence/relevance scoring must have documented definitions. A score is an assessment signal, not proof that a claim is true. Claims without adequate evidence should be marked as uncertain or omitted rather than given invented citations.

### Source and evidence principles

- Keep source metadata separate from extracted evidence passages.
- Link each finding to one or more evidence records and source URLs.
- Preserve the title, URL, retrieval time, and useful page/section locator when available.
- Deduplicate sources and retain provenance when the same source supports multiple findings.
- Do not cite a page merely because it appeared in search results; verify that the retrieved content supports the finding.
- Surface conflicting or insufficient evidence instead of silently resolving it.

## 6. Adaptive-depth behaviour

Branch expansion is a focused graph execution, not a full research restart.

A branch-expansion request should carry at least:

- Research/run ID and selected node ID.
- Selected node title, current insight, and relevant ancestor context.
- Existing source/evidence references for that branch.
- The user's follow-up instruction and requested depth.
- A bounded research budget (for example, maximum search calls, new sources, and refinement iterations).

The workflow should retrieve evidence relevant to that branch, synthesize and critique the new findings, organize them beneath or within the selected node, validate the merge, and preserve all unaffected nodes. The merge must be idempotent where possible so retries do not create duplicate nodes.

## 7. Progress and API direction

The exact API contract will be finalized during implementation. A likely initial shape is:

| Operation | Intended purpose |
|---|---|
| `POST /api/research` | Start a new research run with topic and optional constraints. |
| `GET /api/research/{run_id}/events` | Stream progress and partial-tree events using SSE. |
| `GET /api/research/{run_id}` | Retrieve run status and current/final structured result. |
| `POST /api/research/{run_id}/nodes/{node_id}/expand` | Request targeted expansion of one branch. |

Events should be typed and versionable (for example: `run.started`, `retrieval.completed`, `findings.updated`, `tree.node_added`, `critic.reviewed`, `run.completed`, and `run.failed`). Do not expose private chain-of-thought. Stream concise operational progress, tool activity summaries, counts, and validated partial results.

## 8. Reliability and failure handling

The application should handle at least:

- Search provider timeout, rate limit, or unavailable service.
- Empty or sparse search results.
- Scraping failures, blocked pages, malformed HTML, and JavaScript-heavy pages.
- Duplicate, irrelevant, stale, or low-quality sources.
- LLM timeout, invalid JSON, truncation, and provider errors.
- Critic loops that do not converge.
- Partial failures during branch expansion or persistence.
- Client disconnects during SSE streaming.

Fallback behaviour should be explicit. For example, retain successfully retrieved evidence when one page fails; use the fallback search provider when appropriate; return a partial tree with a clear limitation message when evidence is sparse; and never fabricate citations to make the tree appear complete.

## 9. Evaluation approach

Evaluate at least **5 diverse topics** before expanding to 8. Include technical, business, and general-knowledge questions. Use the same recorded settings where possible and preserve the raw run outputs for inspection.

Measure and report:

- Task completion and useful tree coverage.
- Relevance of retrieved sources and findings.
- Citation support: whether the cited source actually supports the associated insight.
- Unsupported-claim / hallucination observations.
- Duplicate or misplaced nodes.
- Branch-expansion correctness: selected branch changes while unrelated branches remain intact.
- Latency: time to first progress event, time to first useful partial result, and total completion time.
- Failure modes, fallback behaviour, and limitations.

Do not report a single aggregate score without explaining the rubric and sample size. Manual citation checking should be documented separately from model-judged quality.

## 10. Current status

This section must be updated as work is completed.

- [ ] New repository initialized and project configuration verified.
- [ ] Existing ResearchFlow components audited for reuse.
- [x] LangGraph state contract and reducers tested.
- [x] Structured evidence and finding schemas implemented.
- [x] Researcher and retrieval path working.
- [x] Synthesizer producing validated findings with evidence references.
- [x] Critic checking evidence support and coverage.
- [x] Knowledge Organizer producing a validated hierarchical tree.
- [x] Targeted branch expansion preserving unrelated nodes.
- [ ] SSE progress and partial tree updates working.
- [ ] Human-readable UI and JSON output working.
- [x] Sparse-source and provider-failure paths tested.
- [x] Chroma evidence chunking, embedding boundary, indexing, and run filtering tested.
- [x] MongoDB research-session persistence, retrieval, listing, and readiness tested.
- [ ] Evaluation suite and results documented.
- [x] Architecture document and README updated for this backend slice.
- [ ] Final local/deployed run verified and demo recorded.

## 11. Verified backend setup

The backend foundation is implemented in `backend/` and is compatible with
Python 3.12. It currently provides the FastAPI application and `/health`
endpoint. The research workflow uses search/scraping, deterministic evidence
chunking, a separately configured embedding provider, and a persistent Chroma
index. A completed session's node can be researched further with
`POST /api/research/expand`; SSE remains planned.

For a configured research run, set `ARBOR_LLM_MODEL`, `ARBOR_LLM_API_KEY`,
`ARBOR_EMBEDDING_MODEL`, and `ARBOR_EMBEDDING_API_KEY`. Optional settings are
`ARBOR_LLM_BASE_URL`, `ARBOR_EMBEDDING_BASE_URL`, `ARBOR_EMBEDDING_DIMENSIONS`,
`CHROMA_PATH`, and `CHROMA_COLLECTION`. Chroma data is stored locally under
`.data/` by default and is ignored by Git.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
uvicorn app.main:app --app-dir backend --reload
```

Verify the running service at `http://127.0.0.1:8000/health`, or run the test
suite from the repository root:

```bash
pytest
```

## 12. Repository development

See [`PLAN.md`](./PLAN.md) for the implementation sequence, acceptance criteria, and research-build-test loop.

Once the first runnable vertical slice is committed, replace this section with verified setup instructions, required environment variables, migration/setup commands, test commands, and run commands. Never publish API keys or real credentials.

## 13. Deliverables

1. Working local or deployed application.
2. GitHub repository with reproducible setup instructions.
3. 5–8 minute demo video or live walkthrough.
4. Evaluation results covering test topics, citation accuracy, latency, and failure modes.
5. Brief architecture document explaining agent roles, state management, and design decisions.
