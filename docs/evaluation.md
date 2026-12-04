
# Arbor — Research Evaluation

## 1. Overview

Arbor is an agentic research assistant that converts a research question into a source-backed, expandable hierarchical knowledge tree.

This evaluation examines five research topics across technical, business, and general-knowledge domains. The runs were used to assess:

- Research and source retrieval
- Evidence passage processing and embedding
- Finding synthesis and critic review
- Hierarchical knowledge-tree generation
- Targeted branch expansion
- Source and evidence visibility
- Runtime and operational reliability

The evaluation combines actual research-run metrics, observations from the application, and known implementation limitations.

> **Evaluation note:** The reported source, passage, finding, expansion, and runtime values were taken from the completed Arbor sessions and screenshots. Citation accuracy was not measured through a complete manual claim-by-claim audit; therefore, no numerical citation-accuracy score is claimed.

---

## 2. Evaluation Environment and Method

Five completed research sessions were evaluated.

For each session, the following information was recorded where available:

- Research topic and requested depth
- Number of retrieved sources
- Number of processed or embedded passages
- Number of synthesized findings
- Critic decision and refinement count
- Branch-expansion activity
- Total runtime

The application was also inspected through its Map and Outline views, Evidence panel, and Activity panel.

The evaluation focused on whether Arbor produced useful, source-backed findings and whether the user could inspect and deepen selected parts of the research tree.

The sessions were executed using the configured search, embedding, and language-model providers. Provider limits and local embedding performance affected some runs, as described in the failure analysis.

---

## 3. Topic-by-Topic Results

### Topic 1 — Retrieval-Augmented Generation (RAG)

**Research question:**

How does RAG reduce unsupported answers, and where can it still fail?

| Metric | Observed result |
|---|---|
| Status | Completed |
| Requested depth | Medium |
| Sources retrieved | 5 |
| Evidence passages | 50 |
| Findings | 11 |
| Branch expansion | 1 |
| Expansion result | +6 nodes, 0 new sources |
| Runtime | 4m 55s |

#### What worked

Arbor generated findings explaining how RAG grounds model responses in retrieved evidence and why retrieval or generation failures can still produce unsupported answers.

The tree represented several failure modes, including:

- Retrieval failures caused by missing or poorly retrieved evidence
- Incomplete or inadequate context
- Generation that misinterprets or contradicts retrieved passages
- Verification failures when unsupported claims are not detected

The selected finding exposed its supporting evidence passages, source links, relevance score, and confidence score.

Branch expansion added six nodes to the selected branch without replacing the existing tree.

#### Limitations observed

The initial local Ollama embedding configuration was functional but too slow for the larger research workload.

The embedding provider was subsequently changed to a hosted API provider. This improved practical throughput but introduced external request quotas.

The hosted Voyage embedding provider was observed to enforce a limit of approximately three requests per minute for the account configuration used during testing. This caused delays during runs that required repeated embedding requests.

#### Evaluation

The run demonstrated the core RAG research workflow and targeted expansion. It also exposed the trade-off between local embedding performance and hosted-provider rate limits.

---

### Topic 2 — Dense, Sparse, and Hybrid Retrieval

**Research question:**

Compare dense, sparse, and hybrid retrieval for a knowledge-search application.

| Metric | Observed result |
|---|---|
| Status | Completed |
| Requested depth | Medium |
| Sources retrieved | 5 |
| Evidence passages | 50 |
| Findings | 9 |
| Branch expansion | 1 |
| Expansion result | +4 nodes, 0 new sources |
| Runtime | 1m 35s |

#### What worked

The findings distinguished the three retrieval approaches:

- **Sparse retrieval:** lexical or exact-term matching, useful for identifiers, technical terms, and precise phrases.
- **Dense retrieval:** semantic similarity, useful for paraphrases and queries expressed differently from the source text.
- **Hybrid retrieval:** combining lexical and semantic signals to balance exact matching and semantic recall.

The tree included comparative findings and trade-offs rather than presenting retrieval as a single interchangeable technique.

The Outline view made the hierarchy and nested findings readable. Selecting a finding displayed its evidence passages in the side panel.

Branch expansion added four nodes while preserving the existing research tree.

#### Limitations observed

Some findings contained quantitative performance or infrastructure claims. Such claims require careful verification against the original source and its measurement context.

The generated output should not be treated as a controlled benchmark of dense, sparse, and hybrid retrieval. Arbor synthesized information from retrieved sources; it did not execute a comparative retrieval benchmark.

#### Evaluation

This run demonstrated useful comparative synthesis and hierarchical organization. It also highlighted the need to distinguish source-reported metrics from independently measured system performance.

---

### Topic 3 — Generative AI in Customer Support

**Research question:**

How can generative AI change customer-support operations, and what are the trade-offs in quality, cost, and reliability?

| Metric | Observed result |
|---|---|
| Status | Completed |
| Requested depth | Deep |
| Sources retrieved | 14 |
| Evidence passages | 130 |
| Findings | 6 |
| Critic decision | Accepted |
| Refinement passes | 1 |
| Branch expansion | 0 |
| Runtime | 1m 33s |

#### What worked

The run generated findings covering:

- Automation of routine customer inquiries
- Availability and support-workflow efficiency
- Human-agent assistance
- Governance, privacy, and compliance
- Reliability and hallucination risks
- Financial return and implementation uncertainty

The critic requested one refinement pass before accepting the findings.

The final tree displayed source-backed findings with relevance and confidence scores, and the Evidence panel showed supporting passages.

#### Limitations observed

The research included business-impact claims, including cost-per-ticket and return-on-investment figures. These values are dependent on the source's assumptions, customer context, and definition of an AI-resolved ticket.

They should not be interpreted as universal or independently verified financial outcomes.

#### Evaluation

This was the largest retrieval workload among the five topics in terms of source and passage counts. It completed successfully and demonstrated deep research with critic-driven refinement.

---

### Topic 4 — Open-Weight vs. Hosted Language Models

**Research question:**

What are the trade-offs between open-weight and hosted language models for a small AI product team, considering cost, privacy, latency, reliability, and maintenance?

| Metric | Observed result |
|---|---|
| Status | Completed |
| Requested depth | Shallow |
| Sources retrieved | 6 |
| Evidence passages | 20 |
| Findings | 9 |
| Branch expansion | 1 |
| Expansion result | +5 nodes, +1 new source |
| Runtime | 1m 42s |

#### What worked

The generated findings covered several practical trade-offs:

- Self-hosting may become more economical at high usage, depending on infrastructure utilization.
- Local deployment can provide tighter control over data and privacy.
- Local inference can reduce network dependency and latency.
- Self-hosting requires operational maintenance, model evaluation, and infrastructure management.
- Hosted APIs reduce infrastructure responsibilities and provide operational convenience.

The selected branch was expanded successfully, adding five nodes and one new source.

#### Limitations observed

Cost comparisons depend on workload volume, hardware utilization, model size, and operational overhead. The generated findings should be treated as research summaries rather than a financial model.

Some expanded findings reused existing sources, while one new source was added. Expansion therefore demonstrated incremental research, but did not guarantee a completely new source for every added finding.

#### Evaluation

This run demonstrated that Arbor can produce a useful trade-off analysis and deepen a selected branch without restarting the original research.

---

### Topic 5 — Urban Heat and Public Health

**Research question:**

How does urban heat affect public health, and what practical strategies can cities use to reduce its impact?

| Metric | Observed result |
|---|---|
| Status | Completed |
| Requested depth | Medium |
| Candidate sources found | 5 |
| Sources retrieved | 5 |
| Evidence passages processed | 20 |
| Evidence passages embedded | 20 |
| Findings | 6 |
| Critic decision | Accepted |
| Refinement passes | 0 |
| Branch expansion | 0 |
| Runtime | 22 seconds |

#### What worked

The research generated findings about:

- Urban heat islands and prolonged heat exposure
- Cardiovascular stress, dehydration, heat exhaustion, and heat stroke
- Night-time heat and extended exposure
- Disproportionate risks for low-income and marginalized residents
- Heat-action plans, early warnings, and cooling centers
- Urban tree canopy and reflective or permeable surfaces
- Financial support for cooling and weatherization

The Activity panel showed the full sequence from research request through search, reading, embedding, synthesis, critic acceptance, and completion.

All 20 retrieved passages were processed and embedded.

#### Limitations observed

The visible findings repeatedly referenced the same source domain. Although the session reported five sources, the screenshot alone does not establish that those sources were sufficiently independent or diverse.

Source diversity and claim-level support should be checked before treating the output as a fully verified public-health report.

#### Evaluation

This was the fastest completed run. It demonstrated that Arbor can complete a medium-depth research workflow with a small evidence set and no critic refinement.

---

## 4. Aggregate Evaluation

| Topic | Depth | Sources | Passages | Findings | Expansion | Runtime |
|---|---|---:|---:|---:|---|---|
| RAG and unsupported answers | Medium | 5 | 50 | 11 | +6 nodes | 4m 55s |
| Dense, sparse, hybrid retrieval | Medium | 5 | 50 | 9 | +4 nodes | 1m 35s |
| Generative AI in customer support | Deep | 14 | 130 | 6 | None | 1m 33s |
| Open-weight vs. hosted models | Shallow | 6 | 20 | 9 | +5 nodes, +1 source | 1m 42s |
| Urban heat and public health | Medium | 5 | 20 | 6 | None | 22s |

Across the five sessions:

- **5** research topics completed successfully
- **35** source records reported across sessions
- **270** evidence passages reported across sessions
- **41** findings reported across sessions
- **3** sessions included branch expansion
- **15** nodes were added through the reported expansions
- **1** expansion added a new source
- **3** topics used medium depth, **1** deep, and **1** shallow

These totals are the sum of the reported session metrics. They do not represent unique sources or unique findings across topics.

---

## 5. What Worked Well

### Source-backed research

Arbor retrieved sources, processed evidence passages, and attached evidence to synthesized findings. The Evidence panel allowed the user to inspect source passages associated with a selected finding.

### Multi-agent research and review

The workflow completed research and synthesis, with critic review visible in the completed sessions. The customer-support run demonstrated one refinement pass before acceptance; the urban-heat run was accepted without refinement.

### Hierarchical knowledge representation

The Map and Outline views represented findings as a structured knowledge tree rather than only a flat answer.

### Targeted branch expansion

Three of the five evaluated sessions included branch expansion. The reported expansions added nodes while preserving the existing research tree.

### Progress and session visibility

The Activity panel exposed operational stages such as research requested, search complete, reading sources, evidence indexed, synthesis, critic review, tree update, and completion.

### Successful real research runs

The evaluation was conducted using actual completed research sessions rather than relying only on mocked unit tests. The five topics completed successfully after the retrieval and provider-handling fixes.

---

## 6. Failure Modes and Engineering Improvements

### 6.1 Date-filter parsing defect

A retrieval defect caused valid search results to be discarded when the date filter encountered dates in RFC-style formats, such as:

`Thu, 31 Aug 2023 00:00:00 GMT`

The original parsing logic expected a simpler date representation and treated these results as having unverifiable dates.

**Improvement implemented:**

- Date parsing was updated to accept both date formats.
- Retrieval metadata was improved to report the number of raw search results.
- The workflow now provides clearer information when evidence is excluded or unavailable.

This was a retrieval logic defect rather than an absence of search results.

### 6.2 Embedding-provider rate limits

The local Ollama embedding configuration was too slow for larger workloads. Moving to a hosted embedding provider improved throughput but introduced provider request limits.

Voyage returned HTTP 429 errors during repeated embedding requests. The observed account configuration allowed approximately three requests per minute.

**Improvements implemented:**

- Retry delays were bounded.
- `Retry-After` waits were capped.
- Retry waits became interruptible by the Stop action.
- Repeated query embedding was reduced by reusing the same embedding where appropriate.
- Error messages now identify rate-limit failures more clearly.

The retry logic improves resilience but does not remove provider quotas. Rate-limited requests can still increase runtime.

### 6.3 Language-model provider rate limits

Longer research runs and simultaneous language-model calls also encountered HTTP 429 errors from the configured Groq provider.

This is an external API capacity constraint. It can affect latency and run reliability when multiple requests are made close together.

The application was improved to handle provider failures more explicitly rather than leaving the workflow waiting without useful feedback.

### 6.4 Long retry waits and interruption

Previously, retry backoff could accumulate into long waits. The interface could appear stalled while waiting for another progress event.

**Improvements implemented:**

- Retry waits can be interrupted.
- Stop can interrupt the retry process.
- Failure events and saved session errors include more specific provider or workflow messages.
- Retry durations are bounded.

### 6.5 Empty-evidence workflow

When retrieval produced no usable evidence, the workflow could continue into synthesis and critic steps unnecessarily.

**Improvement implemented:**

The workflow now stops early when a new research run has no evidence, with a clearer failure explanation. Later refinement passes preserve previously retrieved evidence when no new evidence is found.

### 6.6 Source diversity and citation verification

Some sessions showed repeated use of the same source domain. The current evaluation did not independently verify every finding against its cited passage.

This remains an evaluation limitation rather than a confirmed system-wide citation defect.

---

## 7. Citation and Grounding Evaluation

Arbor displays source links, evidence passages, relevance scores, and confidence scores for selected findings.

The five completed sessions demonstrated that source evidence was available for inspection through the Evidence panel.

However, **a complete manual citation-accuracy audit was not performed**. Therefore, this evaluation does not claim a percentage of citations that were fully supported.

A future or final manual audit should:

1. Select a representative sample of findings from the five topics.
2. Open each linked source.
3. Compare the finding with the displayed evidence passage and original source.
4. Classify the claim as:
   - Supported
   - Partially supported
   - Unsupported
   - Unverifiable
5. Record the number of findings checked and the number in each category.

The relevance and confidence scores shown in Arbor are reported by the synthesis model. They should not be interpreted as independently calibrated probabilities of factual correctness.

---

## 8. Latency and Performance

The observed runtimes ranged from **22 seconds to 4 minutes 55 seconds**.

Runtime varied with:

- Requested research depth
- Number of retrieved sources
- Number of evidence passages
- Embedding-provider throughput
- Language-model request volume
- Critic refinement
- Provider rate limits and retry waits

The urban-heat run completed in 22 seconds with five sources and 20 passages. The customer-support run processed 130 passages and completed in 1 minute 33 seconds.

The RAG run took 4 minutes 55 seconds and was affected by embedding-provider performance and rate limits.

These results show that Arbor can complete real research runs, but latency is workload- and provider-dependent. The five runs are not a controlled performance benchmark because their topics, depths, evidence volumes, and provider conditions differed.

---

## 9. Overall Conclusion

The five-topic evaluation demonstrates that Arbor can:

- Accept diverse research questions and requested depths
- Retrieve and process source evidence
- Synthesize findings through a multi-agent workflow
- Review findings through a critic stage
- Represent results in a hierarchical knowledge tree
- Display source evidence and model-reported scores
- Expand selected branches without restarting the entire research process
- Persist completed sessions for later inspection

The evaluation also exposed practical engineering constraints, particularly local embedding latency, hosted-provider rate limits, date-filter parsing, and long retry waits.

The most important retrieval and error-handling defects identified during development were addressed. The application completed five real research sessions after those fixes.

Remaining limitations include provider quota dependence, variable runtime, source-diversity concerns in some outputs, and the absence of a complete manual citation-accuracy audit.

Overall, Arbor demonstrates the core requirements of an agentic research assistant with source-backed findings, hierarchical organization, adaptive branch expansion, and operational progress visibility.

---

## 10. Evaluation Scope and Limitations

This evaluation is based on five completed research sessions and the application evidence visible during testing.

It does not claim:

- A controlled comparison of retrieval algorithms
- A benchmark of language-model factual accuracy
- A complete manual citation audit
- A guarantee that all sources are independent or equally reliable
- A fixed runtime guarantee across providers and research depths
- Elimination of external API rate limits

The results should be interpreted as a practical functional evaluation of Arbor's research workflow and its observed behavior under the tested conditions.
