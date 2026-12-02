# Project Plan — Agentic Research Assistant

**Target submission:** Friday, 4 December 2026, 4:00 PM IST  
**Execution mode:** Learn and build in short, verifiable loops.  
**Priority:** Correct, demonstrable core behaviour before breadth or visual polish.

> This plan is a working control document. Update checkboxes only after the behaviour has been implemented and verified. Record changed decisions and evidence rather than leaving stale intentions in the plan.

## 1. Product outcome

Deliver a working assistant that:

1. Accepts a topic and optional depth/domain/source/time/aspect constraints.
2. Uses a LangGraph multi-agent workflow with Researcher, Synthesizer, Critic, and Knowledge Organizer responsibilities.
3. Produces a validated hierarchical tree whose nodes contain concise insights, source links/citations, relevance, and confidence.
4. Expands a selected branch using focused follow-up research while preserving unrelated branches.
5. Streams useful progress and partial tree updates.
6. Handles sparse sources and common provider/scraping/LLM failures honestly.
7. Has evaluation evidence, documentation, and a demo that can be completed within the deadline.

## 2. Non-negotiable engineering rules

- **Trace before changing:** inspect the actual code path and its callers before replacing a component.
- **No assumed functionality:** a README claim, mock response, or happy-path screenshot is not proof of implementation.
- **One source of truth:** define shared-state, API, evidence, and tree contracts before wiring multiple agents to them.
- **Ground every finding:** keep claim → evidence passage → source URL traceability.
- **Bound loops and budgets:** every retry, critic cycle, search expansion, and branch run needs a limit.
- **Preserve partial work:** one failed source or page should not erase successful evidence.
- **Keep scope narrow:** do not add authentication, team collaboration, complex graph visualizations, or unrelated features unless the required workflow is already reliable.
- **Test branch isolation:** expansion must not rebuild or overwrite unrelated tree branches.
- **Protect secrets:** use environment variables and commit only an `.env.example` with placeholder values.
- **Document truthfully:** distinguish implemented, partially implemented, planned, and known limitations.

## 3. The repeatable learning/build loop

Use this loop for every major concept or feature:

1. **Research (understand):** learn the concept and inspect the exact relevant files in the existing ResearchFlow repository.
2. **Specify:** write down the contract, inputs, outputs, invariants, failure cases, and acceptance test before coding.
3. **Spike:** build the smallest isolated example that proves the concept (for example, two parallel nodes writing to a reducer-backed state key).
4. **Implement:** integrate the smallest end-to-end slice into the application.
5. **Test:** run unit tests, integration tests, and at least one realistic manual case.
6. **Inspect:** examine state snapshots, event payloads, persisted records, citations, logs, and UI behaviour—not just the final answer.
7. **Evaluate:** record what worked, what failed, latency, and whether the acceptance criteria passed.
8. **Document and commit:** update README/PLAN/architecture notes and make a small, understandable Git commit.

Do not move on just because the code runs. Move on when the acceptance criteria for that slice pass or when a limitation is explicitly recorded and the next step is chosen.

## 4. Learning sequence (just-in-time, one concept at a time)

| Order | Fundamental | Why it comes here | Practical proof |
|---:|---|---|---|
| 1 | `StateGraph`, state schema, node updates, reducers | Every agent depends on the shared-state contract; parallel writes make reducer behaviour essential. | A small graph where parallel nodes update separate and shared fields, with tests for the merge result. |
| 2 | Nodes, edges, conditional edges, graph lifecycle | Defines the actual control flow and where refinement/termination decisions happen. | A graph with a bounded review loop and explicit terminal path. |
| 3 | Pydantic and structured LLM output | Agent outputs must be validated before they enter shared state or the tree. | Valid and invalid finding/tree payloads are accepted/rejected with useful errors. |
| 4 | Retrieval, scraping, evidence records, citations | Tree quality depends on evidence quality and traceability. | A finding can be traced to a retrieved passage and source URL. |
| 5 | Recursive tree modelling and stable IDs | Needed to organize findings and support safe incremental changes. | A validated tree can be serialized, loaded, traversed, and updated. |
| 6 | Targeted branch expansion and merge semantics | The key product differentiator; requires stable IDs and evidence contracts first. | Expand one node and prove unrelated branches remain unchanged. |
| 7 | SSE and frontend incremental state | Add streaming once backend events and partial result contracts are stable. | UI displays progress and applies partial tree events without duplicate nodes. |
| 8 | Evaluation and reliability | Measures whether the complete workflow is useful and honest. | Repeatable topic suite with citation audit, failure log, and latency measurements. |

### Next learning session: reducers

Understand reducers with a tiny example before changing application code:

- A graph node usually returns a **partial state update**, not a replacement for the entire state.
- A state key without a reducer generally follows the graph's default update behaviour; a reducer defines how an incoming value is combined with the existing value for that key.
- If two parallel nodes both contribute errors or evidence to the same list, a reducer can combine those contributions instead of one update overwriting another.
- A reducer must be designed for the data shape and concurrency semantics. Blind list concatenation can create duplicates; custom reducers may need stable-ID deduplication or conflict rules.
- `TypedDict` describes the expected state shape for static type checking. It does **not** automatically validate values at runtime. Use Pydantic or explicit validation at trust boundaries.

Proof required: write tests for two updates, an empty update, duplicate contributions, and conflicting updates. Then compare the test outcome with the reducer currently used in ResearchFlow; do not assume it has the desired semantics until verified.

## 5. Build phases and exit criteria

The deadline is close, so phases are ordered by risk and dependency. Work on the smallest end-to-end product before optional refinements.

### Phase 0 — Repository bootstrap and audit

- [x] Create the repository foundation and preserve this `README.md` and `PLAN.md`.
- [x] Add a suitable `.gitignore`, `.env.example`, and initial backend project folders.
- [x] Add a minimal FastAPI app, centralized settings, `/health` endpoint, and a passing health test.
- [x] Separate runtime and development dependencies with Python 3.12-compatible pins.
- [ ] Decide on a license before distribution.
- [ ] Record the exact ResearchFlow commit/branch inspected and the files/components considered reusable.
- [ ] Run the existing backend and frontend, if possible; record current commands and failures.
- [ ] Verify LLM provider configuration, model name, token limits, timeouts, search fallback, persistence, and current SSE behaviour from code/config—not from README claims.

**Exit:** a reproducible baseline and an explicit reuse/change list.

### Phase 1 — State contract and minimal graph

- [x] Define request, evidence, finding, critic feedback, tree, expansion request, progress event, and error structures.
- [x] Decide which fields are single-writer and which fields need reducers.
- [x] Add reducer tests for concurrent contributions, duplicates, and conflicts.
- [x] Build a minimal StateGraph with clear nodes, edges, conditional routing, and a bounded loop.
- [ ] Capture state transitions during a local run.

**Exit:** graph control flow and state merge behaviour are explainable and tested.

### Phase 2 — Evidence-first retrieval and synthesis

- [x] Normalize search results into source records.
- [x] Fetch and extract useful page text with per-source timeout and size limits.
- [x] Deduplicate by canonical URL and preserve source metadata.
- [x] Store evidence passages with source IDs and available locators.
- [x] Chunk evidence deterministically and index it in Chroma with run metadata.
- [x] Add a separately configured embedding provider with vector validation.
- [x] Generate atomic findings linked to evidence IDs.
- [x] Validate structured outputs; handle invalid/truncated responses with bounded repair or clear failure.
- [ ] Add source-quality and freshness signals where data is available.

**Exit:** a small research run produces findings whose citations can be manually verified against retrieved evidence.

### Phase 3 — Critic and Knowledge Organizer

- [x] Critic checks evidence support, source diversity/quality, missing aspects, contradictions, and unsupported claims.
- [x] Define a bounded refine/research decision and a clear stop condition.
- [x] Organizer groups findings into topic → subtopic → finding nodes.
- [x] Validate stable node IDs, parent-child links, source references, and required node fields.
- [ ] Mark weakly supported findings honestly; do not invent citations or certainty.

**Exit:** a valid tree is produced from evidence, and a failed validation is recoverable or reported clearly.

### Phase 4 — Targeted branch expansion

- [ ] Define expansion API input: run ID, selected node ID, follow-up instruction, desired depth, and budget.
- [ ] Load the existing tree and selected-node/ancestor context.
- [ ] Restrict retrieval and synthesis to the selected branch's research intent.
- [ ] Critique new evidence and organize only the incremental findings.
- [ ] Merge by stable IDs and explicit duplicate/conflict rules.
- [ ] Preserve unrelated branches and the prior tree if expansion fails.
- [ ] Add tests for unknown node, repeated request, duplicate source, partial failure, and unrelated-branch invariance.

**Exit:** a branch can be expanded without rerunning the full investigation, and regression tests prove the rest of the tree remains unchanged.

### Phase 5 — Streaming, persistence, and UI

- [ ] Emit typed progress events for run start, retrieval, findings, review, tree changes, expansion, completion, and failure.
- [ ] Stream events with SSE and handle reconnect/disconnect behaviour appropriately.
- [ ] Send partial tree updates only after they pass schema validation.
- [ ] Persist run state/tree in a way that allows a later branch expansion to load the previous tree.
- [x] Persist current research sessions and results in MongoDB with stable IDs.
- [ ] Build a readable expandable tree UI with node detail, sources, score explanations, loading state, and error/empty states.
- [ ] Ensure the UI can also display a structured JSON result.

**Exit:** a user can run research, see progress, open a node, inspect sources, expand it, and see the merged result.

### Phase 6 — Evaluation, hardening, and submission

- [ ] Create 5 diverse topics first; add up to 8 if time permits without sacrificing quality.
- [ ] Include technical, business, and general-knowledge coverage.
- [ ] Record settings, run IDs, latency, source counts, tree size, and failures.
- [ ] Manually audit a sample of claims against cited sources and report the sample size/method.
- [ ] Test sparse results, dead URLs, blocked pages, provider timeout/rate limit, malformed LLM JSON, critic non-convergence, and expansion failure.
- [ ] Fix high-severity defects; do not chase cosmetic work while core requirements fail.
- [ ] Write the architecture document and update README with verified setup/run/test instructions.
- [ ] Prepare a 5–8 minute demo: input → progress → tree → node evidence → branch expansion → evaluation/limitations.
- [ ] Record and review the demo; verify the deployed/local application from a clean session.
- [ ] Submit repository, working app link or local run instructions, demo, evaluation results, and architecture document by the deadline.

**Exit:** all deliverables are present, reproducible, and accurately describe the implementation.

## 6. Evaluation matrix

Start with five topics, then expand to eight if time and system stability allow.

| Topic class | Example topic | What to inspect |
|---|---|---|
| Technical | How does RAG reduce unsupported answers, and where can it still fail? | Technical coverage, retrieval evidence, distinction between retrieval and generation errors. |
| Technical | Compare dense, sparse, and hybrid retrieval. | Balanced comparison, correct terminology, source attribution. |
| Technical/business | How are multi-agent workflows used in software engineering? | Current examples, realistic limitations, source quality. |
| Business | How might generative AI change customer-support operations? | Business impact, trade-offs, evidence quality, date awareness. |
| General knowledge | How does urban heat affect public health and city planning? | Cross-domain organization, reliable sources, conflicting evidence. |
| Optional | What are the trade-offs of open-weight and hosted language models? | Freshness, comparison structure, source recency. |
| Optional | How do semiconductor supply chains create strategic dependencies? | Multi-level hierarchy, geography, source diversity. |
| Optional | How do renewable energy storage options compare? | Comparison quality, quantitative claim verification. |

For each run, record at least: topic, constraints, timestamp, duration, time to first useful update, source count, usable-source count, node count, citation audit result, observed unsupported claims, and failure/notes.

### Citation audit rubric

For a manually selected sample of leaf nodes, label each citation:

- **Supported:** cited page directly supports the associated insight.
- **Partially supported:** source is relevant but supports only part of the wording or requires qualification.
- **Unsupported:** cited page does not substantiate the claim.
- **Unverifiable:** source could not be accessed or the relevant content was unavailable.

Report counts and denominator. Do not label model self-assessment as a ground-truth citation-accuracy score.

## 7. Risk register and response

| Risk | Impact | Mitigation / fallback |
|---|---|---|
| LLM output is malformed or truncated | Invalid findings/tree | Pydantic validation, bounded repair, smaller batches, clear partial failure. |
| Search returns poor or sparse evidence | Shallow or misleading tree | Query refinement, provider fallback, minimum evidence checks, disclose coverage limits. |
| Sources do not support generated claims | Citation failure | Evidence-passage linkage, critic review, manual audit, omit unsupported claims. |
| Critic loop repeats without progress | High latency/cost | Iteration and tool budgets, progress-based stop condition, preserve current best result. |
| Branch expansion overwrites the tree | Data loss / broken feature | Stable IDs, isolated merge function, snapshot and regression tests. |
| SSE event and UI state drift | Inconsistent display | Typed event schema, event IDs/versioning, fetch canonical state after reconnect. |
| Time spent polishing UI before core works | Missed requirements | Prioritize backend vertical slice and branch expansion; keep UI functional and minimal. |
| Deployment configuration fails near deadline | Demo unavailable | Verify deployment early; retain a tested local demo path and recorded walkthrough. |

## 8. Priority policy

**P0 — Must work:** research input; multi-agent graph; grounded findings; hierarchical tree; citations; branch-specific expansion; structured output; usable progress; basic failure handling; 5-topic evaluation; README/architecture/demo.

**P1 — Improve if P0 is stable:** 6–8 topics; richer filters; more nuanced scoring; reconnect/resume polish; visual refinement; additional source-quality heuristics.

**Out of scope unless everything above is complete:** user accounts, collaborative workspaces, complex graph analytics, broad knowledge-base ingestion, autonomous long-running agents, and feature-rich administration.

## 8A. Deadline schedule (IST)

This is a delivery schedule, not a reason to skip validation. If a phase slips, cut P1 scope before weakening P0 correctness.

| Window | Main outcome | Must finish by end of window |
|---|---|---|
| **Tue 1 Dec — tonight** | Repository and design baseline | Create repo; commit README/PLAN; inspect and run the reusable baseline; settle the state/evidence/tree contracts.
| **Wed 2 Dec** | Backend research vertical slice | Reducer/state tests; runnable LangGraph flow; retrieval and evidence records; validated findings; first persisted or exportable tree.
| **Thu 3 Dec** | Required differentiators | Critic + Organizer; branch-specific expansion with preservation tests; SSE progress; minimum functional tree UI; begin the 5-topic evaluation.
| **Fri 4 Dec — morning** | Stabilization and evidence | Finish evaluation; fix P0 defects; complete architecture document and verified README; test clean startup and one full branch-expansion demo.
| **Fri 4 Dec — by 1:00 PM** | Feature freeze | No new features. Only release-blocking fixes, deployment verification, and demo preparation.
| **Fri 4 Dec — 1:00–3:00 PM** | Final submission package | Record/review the 5–8 minute demo; verify GitHub links, app link or local instructions, evaluation file, and architecture document.
| **Fri 4 Dec — before 4:00 PM** | Submit | Reply all with the completed deliverables, leaving a buffer rather than aiming for exactly 4:00 PM.

If deployment becomes unstable, the problem statement permits a local application. Keep a known-good local run path and make the demo reproducible; do not sacrifice the working app to chase deployment polish.

## 9. Definition of done

A feature is done only when:

- Its inputs and outputs are documented.
- Its happy path works in a real run.
- Its important failure paths return understandable outcomes.
- Automated tests cover its key invariants.
- Logs/events make it diagnosable.
- It does not break previously accepted behaviour.
- README/architecture notes match the actual implementation.

The project is submission-ready only when a clean run demonstrates the complete core journey, evaluation results are recorded, and the demo/architecture material is consistent with the code.

## 10. Decision log

Record important decisions here with date, context, options considered, decision, and consequence. Example entries should be added only after the decision is actually made.

| Date | Decision | Reason / consequence |
|---|---|---|
| 2026-12-01 | Initial project plan drafted; ResearchFlow treated as a reusable foundation, not a verified finished implementation. | Reuse must be confirmed against the current source and tested before relying on it. |
