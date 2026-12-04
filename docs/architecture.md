# Arbor architecture

This document describes the checked-in implementation. The frontend submits
research requests to the FastAPI backend; the backend coordinates retrieval,
model calls, evidence indexing, streaming, persistence, and branch expansion.

## Request inputs and current support

`frontend/src/components/Composer.tsx` constructs the `ResearchRequest` type in
`frontend/src/api/types.ts`. The request goes to
`POST /api/research/stream` through `frontend/src/api/client.ts`. Pydantic's
`ResearchRequest` in `backend/app/contracts.py` is the runtime API boundary.

| Input | Current behavior |
|---|---|
| Topic | Used as the search query, Chroma query, and model topic. |
| Aspects | Appended to the retrieval query. They are not separately passed as synthesis instructions. |
| Depth | Supports shallow, medium, and deep research modes. The selected depth is passed through the research request and used to control the research workflow's effort and scope. |
| Preferred domains | UI disabled and labeled unsupported. Non-empty API values are rejected. Search providers do not apply this preference. |
| Preferred sources | UI disabled and labeled unsupported. Non-empty API values are rejected. The providers do not filter by publication or source type. |
| Start/end date | UI disabled and labeled unsupported. Any non-empty API date value is rejected. Search results do not provide reliable date filtering in this adapter. |
| Max refinements | Bounds how many Critic-requested retrieval loops may run (0–3). |

The UI continues to send neutral defaults for disabled fields. Validation
prevents API clients from believing unsupported options were applied.

## Frontend boundaries

- `frontend/src/Router.tsx` selects the landing, sign-in, sign-up, or guarded
  workspace route. Firebase auth state prevents the workspace from flashing
  before session restoration completes.
- `frontend/src/auth/` initializes the Firebase Web App, handles Google and
  email/password flows, and exposes the current signed-in user.
- `frontend/src/api/client.ts` is the HTTP boundary. It gets the current
  Firebase ID token, sends it as `Authorization: Bearer ...`, and parses JSON
  errors. Its streaming client incrementally parses the POST response body.
- `frontend/src/App.tsx` and `frontend/src/components/` implement the research
  workspace, session navigation, tree/outline views, evidence inspector, and
  branch expansion interaction.
- `frontend/src/state/` holds in-memory workspace state. It is not the durable
  session store; the app reloads history from authenticated backend endpoints.

`VITE_API_BASE_URL` is prefixed to API paths in the built client. In local
development, `frontend/vite.config.ts` proxies `/api`, `/health`, and `/ready`
to the backend (default `http://127.0.0.1:8000`); `ARBOR_API_TARGET` overrides
that local target. Vite's proxy does not configure production CORS.

## Agents and graph

`backend/app/workflow/graph.py` compiles a LangGraph `StateGraph` with four
nodes:

1. **Researcher** calls the retrieval service, then upserts evidence chunks in
   Chroma.
2. **Synthesizer** queries up to eight run-scoped Chroma passages and asks the
   structured model for findings. The graph drops references to evidence that
   was not supplied and drops findings with no valid evidence references.
3. **Critic** evaluates finding support and coverage against retrieved
   passages. `revise` routes to Researcher while the request's bounded
   refinement budget permits it.
4. **Knowledge Organizer** deterministically makes one root and finding-backed
   child nodes with citations. It does not call another model to cluster or
   create deeper hierarchy.

The model boundary in `backend/app/services/model.py` uses an
OpenAI-compatible chat-completions API with JSON output. Invalid structured
output gets one bounded repair attempt. It receives topic and evidence; the
request depth and constraint fields are not used to alter prompts.

Retrieval tries Tavily when configured and falls back to DuckDuckGo's
instant-answer endpoint when the primary fails or returns no hits. It fetches
the resulting pages with HTTPX, extracts text with BeautifulSoup, chunks the
content deterministically, and embeds passages using a separately configured
Voyage AI `voyage-4-lite` endpoint. Document embedding requests use
`input_type=document`; query embeddings use `input_type=query`. Both request
1024 dimensions. Chroma stores vectors, text, and filterable provenance;
citations come from persisted source records.

## Shared state

`backend/app/workflow/state.py` defines the LangGraph `TypedDict`. It describes
state for static use but is not runtime validation. Pydantic models in
`backend/app/contracts.py` validate requests, evidence, findings, critic
results, and trees.

Reducers merge `sources`, `evidence`, and `findings` by stable IDs, replacing a
matching prior value during refinement. Warnings are unique and preserve first
occurrence order. Other workflow outputs are single-writer fields. Branch
expansion adds branch context and tracks whether web research ran and which
nodes were added.

## API, streaming, and cancellation

- `POST /api/research` runs the same graph and returns a complete
  `ResearchResult` after it finishes.
- `POST /api/research/stream` returns Server-Sent Events. It emits session
  start, operational activity from inside retrieval/indexing, graph progress,
  critic progress, partial tree, and terminal completion/failure/cancellation
  events. The React client parses these events and updates workspace state.
- `GET /api/research/{session_id}` and `GET /api/research` retrieve persisted
  sessions; `PATCH` renames a session, `DELETE` removes it, and `POST .../cancel`
  requests cancellation of an active stream.
- `POST /api/research/expand` deepens a selected node synchronously.

The graph is synchronous and runs in a worker thread for both research
endpoints. The streaming route bridges worker output to an async queue. A
browser disconnect does not cancel the backend task. Explicit cancellation is
checked at progress reports and graph-node boundaries; an in-flight HTTP or
model request is not interrupted. Research and cancellation coordination are
process-local, so this implementation is not a multi-worker job queue.

### Route inventory

| Method and path | Behavior | Authentication |
|---|---|---|
| `GET /health` | Process liveness only. | Public |
| `GET /ready` | Pings configured MongoDB; returns 503 when persistence is unavailable. | Public |
| `POST /api/research` | Runs a complete workflow and returns `ResearchResult`. | Firebase bearer token |
| `POST /api/research/stream` | Runs a workflow and streams typed SSE event payloads. | Firebase bearer token |
| `GET /api/research` | Lists sessions owned by the current UID; supports bounded `limit` and `offset`. Also attempts eligible legacy claim. | Firebase bearer token |
| `GET /api/research/{session_id}` | Loads a session only when owned by the current UID. | Firebase bearer token |
| `PATCH /api/research/{session_id}` | Renames an owned session. | Firebase bearer token |
| `DELETE /api/research/{session_id}` | Deletes an owned MongoDB session and best-effort deletes indexed Chroma records. | Firebase bearer token |
| `POST /api/research/{session_id}/cancel` | Requests cancellation of an active run in this backend process. | Firebase bearer token |
| `POST /api/research/expand` | Expands the specified node of an owned session synchronously. | Firebase bearer token |

Pydantic request/response models in `backend/app/contracts.py` define research
inputs and result structures; persisted sessions and expansion records are in
`backend/app/persistence/models.py`. Missing and non-owned sessions use the
same not-found behavior. Research routes require MongoDB to persist ownership
and results; `/health` can succeed while `/ready` fails.

### SSE event behavior

The streaming endpoint is a `POST`, so the browser client uses `fetch` with an
`Accept: text/event-stream` header and incrementally parses the response body;
it does not use the browser `EventSource` API. Each SSE frame has the event
type plus JSON data containing an `event_type` and `data`. Events include
session creation, operational activity, graph progress, partial tree updates,
and terminal complete, failed, or cancelled states. Operational events report
tool/activity status rather than private model reasoning. The route stores the
session before graph execution and updates it as progress/results become
available. A disconnect by itself does not stop the worker.

## Persistence and indexes

MongoDB stores one JSON-shaped `ResearchSession` document per run, including
the request, lifecycle status/timestamps, sources, evidence, final findings,
citations, tree, errors, completion counts, and branch-expansion audit records.
The repository supports atomic status transitions for expansion locking.
Startup marks runs orphaned by a restart as failed and releases interrupted
expansion locks while retaining the previous tree. Research endpoints return
service unavailable if MongoDB is not configured or cannot persist sessions.

Chroma is a separate persistent local index (default path `./.data/chroma`).
Voyage data is stored in a collection named from the configured base collection,
provider, model, and dimensions (by default
`arbor_evidence__voyage_voyage_4_lite__1024d`). Collection metadata records the
same provider/model/dimensions and prevents a mismatched collection from being
opened. Embeddings are cached by provider, model, dimensions, and exact chunk
text, and records are scoped by run ID for retrieval. Deleting a session also
attempts to delete its indexed evidence; MongoDB and Chroma are not a single
transaction.

The previous unversioned `arbor_evidence` collection is not modified or deleted.
`backend/scripts/migrate_chroma_embeddings.py` copies its stored chunk text and
metadata into the Voyage collection after regenerating vectors. It is an
explicit command, not a startup side effect; existing sessions can use the new
index for branch expansion after the command completes.

## Branch expansion

`backend/app/services/branch_expansion.py` validates the completed session and
node, uses an atomic `completed` to `expanding` transition as a per-session
lock, and builds a focused request from the selected node, optional user
instructions, and ancestor/topic context. The graph first queries the existing
index. If at least two indexed sources are not already cited by that subtree,
it can reuse them without a web search; otherwise it searches again. New
evidence is filtered against already indexed source IDs, findings receive
stable content-derived IDs, and the merge adds children under the target while
preserving other branches. A repeated completed expansion with the same
normalized instructions is returned as a duplicate. Failures restore the prior
tree and release the expansion lock when persistence permits.

Expansion has no SSE progress stream. Its record reports whether web research
ran, added nodes, refinements, warnings, and status. Evidence index updates and
MongoDB persistence are separate operations, so an index update can outlive a
failed session update.

## Authentication and session ownership

The React client initializes Firebase from the six `VITE_FIREBASE_*` Web App
values and supports Firebase email/password and Google sign-in. The API does
not use the Admin SDK. `backend/app/auth/firebase.py` verifies a bearer Firebase
ID token against Google's cached public signing keys, requiring the configured
project audience, Firebase issuer, valid expiry, and a non-empty subject. The
backend project is selected by `ARBOR_FIREBASE_PROJECT_ID` (with
`FIREBASE_PROJECT_ID` accepted as a compatibility alias). If this is unset,
protected API routes return 503; missing or invalid tokens return 401.

Research routes apply the `current_user` dependency. New sessions store the
verified Firebase UID in `owner_uid`; list queries filter by UID and individual
session operations check ownership. The client never supplies the owner UID.
The root landing and Firebase sign-in pages are public; authenticated app
routes are guarded in `frontend/src/Router.tsx`.

### One-time legacy session claim

Sessions created before Firebase ownership was introduced may have no
`owner_uid`. They are not generally visible to signed-in accounts. On a session
list request, `backend/app/services/legacy_claim.py` allows the configured
account to claim eligible legacy sessions only when the verified token has a
verified email, Google sign-in provider, and email matching
`ARBOR_LEGACY_OWNER_EMAIL`; `ARBOR_LEGACY_CLAIM_BEFORE` limits the eligible
creation time. The Mongo repository pins the claimant and claimed session IDs
in the `legacy_session_claim_v1` marker and writes UID ownership to the
eligible records. This is a one-time, retry-safe migration, not an ongoing
email-based access rule. Once the marker and owner UIDs are persisted, the two
legacy settings may be removed; the stored UID ownership and research records
remain. `ARBOR_FIREBASE_PROJECT_ID` and MongoDB configuration remain needed
for normal authenticated access.

## Error handling and reliability

- Provider/configuration failures with known causes are converted into
  user-facing failure messages; unknown workflow errors use a generic failure
  message rather than returning internal exception details.
- Structured model output gets one bounded repair attempt. Evidence references
  not supplied to the Synthesizer and findings without valid evidence links are
  removed before organization.
- Critic-driven iterations are limited by request validation (`max_refinements`
  0–3). Search results and page retrieval can be sparse or unavailable; Tavily
  falls back to a DuckDuckGo instant-answer adapter.
- MongoDB startup recovery marks runs interrupted by process restart as failed
  and releases interrupted expansion locks while retaining the prior tree.
- Streaming cancellation is cooperative. An active provider call can finish
  before a cancellation check, and a browser disconnect does not cancel the
  run. Active-task maps and coordination locks are local to one process.
- MongoDB and Chroma do not share a transaction. Session deletion treats
  Chroma cleanup as best effort, and an expansion's index writes may survive a
  failed MongoDB update.
- There is no CORS middleware in `backend/app/main.py`. The local Vite proxy
  avoids cross-origin requests in development; production browser access from
  Vercel requires an origin-specific CORS policy in the deployed request path.

## Deployment and production data flow

The configured frontend URL is
`https://agentic-research-assistant-khaki.vercel.app/`; it is a Vite build
served by Vercel. `VITE_API_BASE_URL` is embedded at frontend build time and
points to `https://agentic-research-assistant-8lqj.onrender.com`. The backend
FastAPI service runs on Render. MongoDB Atlas stores durable session documents;
the backend's local Chroma directory stores the separately versioned evidence
index. Firebase Authentication handles browser sign-in, and the backend
validates ID tokens using Google's public keys. Search, chat-model, and
embedding providers are outbound integrations from the backend.

```mermaid
sequenceDiagram
    participant Browser
    participant Firebase
    participant API as FastAPI on Render
    participant Mongo as MongoDB
    participant Graph as LangGraph and providers
    participant Chroma
    Browser->>Firebase: Sign in (Google or email/password)
    Firebase-->>Browser: ID token
    Browser->>API: POST research request + bearer token
    API->>Firebase: Fetch/cache public signing keys; verify token claims
    API->>Mongo: Create owned session (Firebase UID)
    API->>Graph: Run graph in worker thread
    Graph->>Chroma: Store and query run-scoped evidence vectors
    Graph-->>API: Progress, partial tree, and final result
    API-->>Browser: SSE events or JSON result
    API->>Mongo: Persist lifecycle and research result
    Browser->>API: List/get session + bearer token
    API->>Mongo: Query only records owned by verified UID
    Mongo-->>Browser: Session history through API
```

No Vercel or Render service blueprint is checked into this repository. Hosting
build/start commands, environment values, MongoDB access, persistent-disk
mounts, and production CORS therefore live in hosting configuration. Chroma
survives a Render replacement only if its configured path is on a persistent
disk; MongoDB session history is independent of that local index. Browser
requests to the deployed API also require CORS to allow the exact Vercel origin,
`Authorization`, `Content-Type`, and the API methods/preflight.

The full variable list and deployment steps are maintained in the repository
[README](../README.md). The backend settings additionally accept selected
legacy names for MongoDB, LLM, Tavily, Voyage, embedding timeouts/batch size,
chunk limits, and Firebase project ID; deployment should prefer the canonical
`ARBOR_*` names documented there.

## Known limitations

- Depth, preferred domains, preferred sources, and date ranges are unsupported
  and rejected when non-default values reach the API.
- Aspects only alter the retrieval query; there is no guarantee they are
  covered, and they are not separate synthesis/critic instructions.
- The DuckDuckGo adapter uses an instant-answer endpoint, which may return no
  useful results. Tavily is optional, and web pages may block scraping or have
  sparse content.
- Research requires configured chat and Voyage API credentials. Search, model,
  and embedding calls can be slow or fail; embedding calls require network
  access to Voyage AI.
- The organizer currently produces a one-level tree. Scores are model outputs
  and are not calibrated probabilities.
- Unit tests use fakes for external services. They do not establish live
  provider availability, citation correctness, resource use, or production
  multi-process behavior.
