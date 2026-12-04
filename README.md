# Arbor — Research that grows with your questions

Arbor turns a research question into a source-grounded knowledge tree. It searches and reads web pages, extracts evidence, asks a language model to synthesize and critique findings, then lets you explore citations and deepen a selected branch without restarting the whole investigation.

## Problem and goals

Research answers are often long and linear. It can be hard to see how subtopics relate, trace an individual claim to its sources, or investigate one gap without repeating the research. Arbor aims to make research navigable and iterative: organize findings hierarchically, keep evidence and source links attached, show progress while a run is active, and preserve completed work between visits.

## Live application

- **Frontend:** [https://agentic-research-assistant-khaki.vercel.app/](https://agentic-research-assistant-khaki.vercel.app/)
- **Backend:** [https://agentic-research-assistant-8lqj.onrender.com](https://agentic-research-assistant-8lqj.onrender.com) — liveness at `/health`; MongoDB readiness at `/ready`.

Research endpoints require a signed-in Firebase account. Backend health endpoints are public.

## Screenshots

No screenshot asset is currently included in the repository. Add a screenshot under `docs/images/` and link it here when one is available. Capture only demo or otherwise non-sensitive research.

## Implemented features

- Firebase email/password accounts and Google sign-in, with Firebase ID-token verification by the API.
- A LangGraph workflow with Researcher, Synthesizer, Critic, and Knowledge Organizer steps; the Critic can request a bounded additional retrieval and synthesis pass.
- Tavily search when configured, with a DuckDuckGo instant-answer fallback; HTTPX page fetching, BeautifulSoup extraction, evidence chunking, and Voyage AI embeddings.
- Evidence-grounded findings and citations displayed in a navigable tree, with source, evidence, and activity views.
- POST-based Server-Sent Events for research progress, partial results, and terminal state.
- MongoDB persistence for sessions, ownership, research results, lifecycle state, and expansion records. Session history is account-specific and survives frontend redeploys.
- Synchronous selected-branch expansion that reuses indexed evidence where possible, preserves unrelated branches, and records expansion outcomes.
- One-time claiming of eligible pre-authentication sessions by the configured verified Google account.
  
The Organizer currently produces a root with finding-backed child nodes; it does not generate a multi-level taxonomy. Research supports shallow, medium, and deep modes, domain restrictions, date ranges, and best-effort source preferences. See [docs/architecture.md](docs/architecture.md) for implementation and limitations.

## How a research session works

1. Sign in, enter a topic, and optionally add aspects to investigate. The app submits a request to the backend and streams progress.
2. The Researcher searches and fetches pages, extracts text, embeds chunks, and adds them to the Chroma evidence index.
3. The Synthesizer uses run-scoped passages to produce structured findings. The Critic checks support and coverage and may request another bounded pass.
4. The Knowledge Organizer builds the current one-level tree. The API saves the session and the UI displays its findings and citations.
5. Select a node and request deeper research. Arbor builds a focused request using the node and its ancestor context, then merges new children while retaining other branches.

Research history in MongoDB is distinct from Chroma, which is a retrieval cache/index for evidence. The app currently displays the eight recovered historical sessions after their one-time ownership claim. Redeploying the frontend does not erase those MongoDB records.

## Technology

| Area | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Authentication | Firebase Authentication (email/password and Google); backend verifies Firebase ID tokens |
| API | Python 3.12, FastAPI, Pydantic, Uvicorn |
| Workflow | LangGraph |
| Search and page extraction | Tavily (optional), DuckDuckGo instant-answer endpoint, HTTPX, BeautifulSoup |
| Embeddings and retrieval | Voyage AI `voyage-4-lite` (1024 dimensions), ChromaDB |
| Persistent sessions | MongoDB via Motor |
| Chat model | Configurable OpenAI-compatible chat-completions endpoint |
| Frontend hosting | Vercel |
| Backend hosting | Render |

## Architecture at a glance

```mermaid
flowchart LR
    U[Browser: React app] -->|Firebase ID token + JSON/SSE| API[FastAPI on Render]
    U -->|Sign-in| FB[Firebase Authentication]
    API -->|Verify token keys| FB
    API --> G[LangGraph research workflow]
    G --> S[Search and page retrieval]
    G --> L[OpenAI-compatible chat model]
    G --> E[Voyage embeddings]
    E --> C[(Chroma evidence index)]
    API --> M[(MongoDB session history)]
    G -->|progress and partial tree| U
    M -->|owned sessions| U
```

MongoDB is the durable source for session history. Chroma stores vectors and evidence metadata for retrieval and can be rebuilt from retained source/chunk data using the explicit migration utility; it is not the session-history database. The current Render deployment configuration is managed on the hosting platform and is not checked into this repository. Full details are in [docs/architecture.md](docs/architecture.md).

## Prerequisites

- Python 3.12
- Node.js 20.19+ or 22.12+ and npm (the Vite version's supported Node ranges)
- A MongoDB instance, such as MongoDB Atlas
- Firebase project with Authentication enabled
- A chat-completions provider and a Voyage AI API key; Tavily is optional

## Local development

### Backend

From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
cp .env.example .env
```

Fill in the backend settings described below, then run:

```bash
uvicorn app.main:app --app-dir backend --reload
```

The API is available at `http://127.0.0.1:8000`. `GET /health` checks process liveness; `GET /ready` checks MongoDB connectivity. Research routes also require a valid Firebase sign-in and configured model and embedding providers.

### Frontend

In a second terminal:

```bash
cd frontend
npm ci
cp .env.example .env.local
npm run dev
```

Fill in Firebase web-app values. In local development Vite proxies `/api`, `/health`, and `/ready` to `http://127.0.0.1:8000` by default, so `VITE_API_BASE_URL` can remain unset. `ARBOR_API_TARGET` can point the development proxy at another backend. Open the URL printed by Vite (usually `http://localhost:5173`).

## Environment variables

Use placeholders in local and hosted configuration; never commit real credentials. The root `.env.example` and `frontend/.env.example` provide templates. The backend loads a root `.env`; Vite reads `frontend/.env.local` locally and Vercel project environment variables in production.

### Frontend — Vercel and local `.env.local`

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Backend origin prepended to API requests. Set to `https://agentic-research-assistant-8lqj.onrender.com` in Vercel. Leave unset for the local Vite proxy. |
| `VITE_FIREBASE_API_KEY` | Firebase Web App client configuration. |
| `VITE_FIREBASE_AUTH_DOMAIN` | Firebase Auth domain, typically `your-project.firebaseapp.com`. |
| `VITE_FIREBASE_PROJECT_ID` | Firebase project identifier used by the client. It must match the backend project. |
| `VITE_FIREBASE_STORAGE_BUCKET` | Firebase Web App storage-bucket configuration value. |
| `VITE_FIREBASE_MESSAGING_SENDER_ID` | Firebase Web App sender identifier. |
| `VITE_FIREBASE_APP_ID` | Firebase Web App identifier. |

These Firebase web configuration values are public client identifiers, not Admin SDK credentials. Do not put a Firebase service-account key in frontend settings.

### Backend — Render and local `.env`

| Variable | Purpose |
|---|---|
| `APP_NAME` | FastAPI title; defaults to `Arbor`. |
| `ENVIRONMENT` | Defaults to `development`; currently defined in settings but not used by application logic. |
| `ARBOR_FIREBASE_PROJECT_ID` | Required Firebase project ID for validating bearer ID tokens. Set to `arbor-220e1` in Render. |
| `ARBOR_MONGODB_URI` | MongoDB connection string, e.g. `your-mongodb-connection-string`. Required for session history and research endpoints. |
| `ARBOR_MONGODB_DATABASE` | MongoDB database name, e.g. `Arbor`. |
| `ARBOR_LLM_BASE_URL` | OpenAI-compatible API base URL; defaults to `https://api.openai.com/v1`. |
| `ARBOR_LLM_MODEL` | Chat model name required to run research. |
| `ARBOR_LLM_API_KEY` | Secret key for the configured chat provider. |
| `ARBOR_EMBEDDING_PROVIDER` | Currently must be `voyage`. |
| `ARBOR_EMBEDDING_MODEL` | Currently supported model is `voyage-4-lite`. |
| `ARBOR_EMBEDDING_API_KEY` | Secret Voyage AI API key. |
| `ARBOR_EMBEDDING_DIMENSIONS` | Vector size; currently `1024`. Must match the selected embedding model configuration. |
| `ARBOR_EMBEDDING_BATCH_SIZE` | Maximum number of texts per embedding request; defaults to `32`. |
| `ARBOR_EMBEDDING_TIMEOUT_SECONDS` | Embedding request timeout; defaults to `120`. |
| `ARBOR_MAX_CHUNKS_PER_SOURCE` | Maximum indexed chunks per fetched page; defaults to `10`. |
| `TAVILY_API_KEY` | Optional Tavily search key. If unavailable or search returns no hits, the adapter tries DuckDuckGo. |
| `CHROMA_PATH` | Persistent Chroma directory; defaults to `./.data/chroma`. Hosted persistence depends on the Render disk configuration. |
| `CHROMA_COLLECTION` | Base collection name; defaults to `arbor_evidence`. The active collection is versioned by provider/model/dimensions. |
| `ARBOR_CORS_ORIGINS` | Optional comma-separated browser origins allowed to call the API; defaults to `https://agentic-research-assistant-khaki.vercel.app`. |

The backend also accepts these compatibility aliases for selected settings: `MONGODB_URI`, `MONGODB_DATABASE`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `ARBOR_TAVILY_API_KEY`, `VOYAGE_API_KEY`, `EMBEDDING_TIMEOUT_SECONDS`, `EMBEDDING_BATCH_SIZE`, `MAX_CHUNKS_PER_SOURCE`, and `FIREBASE_PROJECT_ID`. Prefer the canonical names in the table above. `ARBOR_EMBEDDING_PROVIDER`, `ARBOR_EMBEDDING_MODEL`, and `ARBOR_EMBEDDING_DIMENSIONS` have no alternate names.

One-time historical-session claim settings:

| Variable | Purpose |
|---|---|
| `ARBOR_LEGACY_OWNER_EMAIL` | Email of the verified Google account allowed to claim eligible unowned sessions. |
| `ARBOR_LEGACY_CLAIM_BEFORE` | ISO 8601 cutoff; only unowned sessions created before this timestamp are eligible. |

Both settings must be configured for the claim. The successful claim is pinned by the `legacy_session_claim_v1` marker in MongoDB and records Firebase UID ownership. After that marker and ownership records have been confirmed, these variables are no longer needed; removing them does not remove or transfer claimed sessions. The project ID and MongoDB settings remain required. Do not rerun a claim by changing the cutoff or owner after completion.

Development-only Vite setting: `ARBOR_API_TARGET` changes the local proxy target and defaults to `http://127.0.0.1:8000`; it is not a Vercel runtime setting. Optional MongoDB integration tests use `ARBOR_TEST_MONGODB_URI` and `ARBOR_TEST_MONGODB_DATABASE` and should point only to a disposable test database.

## Firebase Authentication setup

1. Create or select the Firebase project and enable **Authentication → Sign-in method → Email/Password** and **Google**.
2. Add the local host (for example `localhost`) and `agentic-research-assistant-khaki.vercel.app` under **Authentication → Settings → Authorized domains**. Add any custom frontend domain there too.
3. Create a Firebase Web App and copy its six client configuration values into local `frontend/.env.local` and Vercel's environment settings. Set the backend `ARBOR_FIREBASE_PROJECT_ID` to the same Firebase project ID.
4. Restart Vite after changing local variables. Redeploy the frontend after changing Vercel environment variables, since Vite embeds them during build.

The browser obtains a Firebase ID token and sends it as a bearer token. The backend verifies its signature and project claims using Google's public signing keys, then scopes session reads and writes to the verified Firebase UID. The API does not accept a client-supplied owner ID.

## MongoDB Atlas and session persistence

Create a database user with access limited to Arbor's database, set `ARBOR_MONGODB_URI` and `ARBOR_MONGODB_DATABASE` in Render, and allow network access from the Render service in Atlas. Use the platform's current outbound networking guidance when restricting Atlas IP access. Do not put Atlas credentials in Vercel or frontend variables.

Each research session is a MongoDB document that includes its Firebase owner UID, request, status, source/evidence records, findings, tree, citations, and expansion history. Research list/get/update/delete operations are ownership-scoped. Existing recovered sessions are stored in MongoDB; they are not browser `localStorage` data and are not lost when the frontend is redeployed. The one-time claim described above attaches eligible legacy records to the configured Google account.

Chroma is a separate evidence vector index used during synthesis and branch expansion. Its data is not the session history. On deployments without a persistent disk, Chroma data may be lost on service replacement or restart; sessions remain in MongoDB, and the vector index must then be rebuilt or evidence fetched again.

## Deployment

The deployed frontend and backend are:

- Vercel: [https://agentic-research-assistant-khaki.vercel.app/](https://agentic-research-assistant-khaki.vercel.app/)
- Render: [https://agentic-research-assistant-8lqj.onrender.com](https://agentic-research-assistant-8lqj.onrender.com)

### Vercel frontend

Configure the project root as `frontend`, use the package's Vite build (`npm run build`) and output directory `dist`. Add `VITE_API_BASE_URL=https://agentic-research-assistant-8lqj.onrender.com` (check the spelling exactly) plus the six `VITE_FIREBASE_*` values, then deploy. The checked-in `frontend/vercel.json` rewrites all routes to `index.html` so that client-side routes load directly.

### Render backend

Configure a Python 3.12 web service rooted at the repository with build command `python -m pip install -r backend/requirements.txt` and start command `uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT`. Add the backend variables above, including Firebase, MongoDB, model, and Voyage settings; add `TAVILY_API_KEY` if desired. Configure a persistent disk mounted at a path used by `CHROMA_PATH` if the vector cache should survive service replacement. The repository does not include a Render blueprint, so service settings and disk must be verified in Render.

### Production origin and CORS

FastAPI installs CORS middleware that allows the origins listed in `ARBOR_CORS_ORIGINS` (default: the Vercel URL above), the `GET`, `POST`, `PATCH`, and `DELETE` methods, and the `Authorization` and `Content-Type` headers. Credentialed CORS is not enabled because authentication uses bearer tokens. Set `ARBOR_CORS_ORIGINS` in Render to allow a different or additional frontend domain.

## Troubleshooting

| Symptom | Checks |
|---|---|
| Sign-in reports an unauthorized domain | Add the exact browser hostname to Firebase Authentication's authorized domains. |
| Authentication is not configured on the server | Set `ARBOR_FIREBASE_PROJECT_ID` in Render and redeploy the backend. |
| Authentication is not configured (sign-in page) | Confirm the `VITE_FIREBASE_*` values locally or in Vercel, and rebuild/restart the frontend. |
| API returns 401 | Sign in again; confirm the frontend Firebase project matches backend `ARBOR_FIREBASE_PROJECT_ID`. |
| Browser reports a CORS or preflight error | Confirm the exact frontend origin is included in `ARBOR_CORS_ORIGINS`. |
| Research returns 405 or sessions fail with a JSON parse error | Confirm `VITE_API_BASE_URL` is spelled correctly in Vercel, then redeploy the frontend. |
| `/health` works but `/ready` or research returns 503 | Check `ARBOR_MONGODB_URI`, database name, Atlas network access, and service logs. `/health` does not check MongoDB. |
| Research says model or embedding configuration is missing | Set `ARBOR_LLM_MODEL`, `ARBOR_LLM_API_KEY`, and `ARBOR_EMBEDDING_API_KEY` in the backend environment, then restart/redeploy. |
| Search returns few or no sources | Configure `TAVILY_API_KEY`; the DuckDuckGo instant-answer fallback can return sparse results, and some pages block fetching. |
| A branch expansion cannot find enough previous evidence | Ensure the session has indexed sources and that Chroma's configured directory is persistent; otherwise expansion may need a fresh web search. |
| Legacy sessions do not appear | Sign in with the verified Google account matching the configured email and check the MongoDB migration marker and cutoff. Once claimed, session ownership is tied to the recorded UID. |

## Security notes

- Never commit `.env`, `.env.local`, API keys, access tokens, MongoDB passwords, or Firebase service-account credentials.
- Treat Firebase web config as public client configuration, but protect provider keys and MongoDB credentials as secrets.
- Use separate, least-privilege credentials for production and local/test environments.
- Avoid broad Atlas network exposure; allow the Render service according to the hosting platform's networking configuration.

## Known limitations and planned work

Implemented limitations: the knowledge tree is one level deep; source preferences only affect the search query and result ranking and are not verified; date filtering drops results without a known publication date; cancellation is cooperative and does not interrupt an in-flight provider call; research coordination is process-local; and expansion is synchronous without SSE progress. Chroma and MongoDB changes are not one transaction.

Potential improvements, not currently implemented, include deeper organization, verified source-type filtering, multi-worker job coordination, and streaming branch expansion. The repository contains evaluation notes in [docs/evaluation.md](docs/evaluation.md); automated tests use provider fakes and do not prove live provider quality or production scale.
