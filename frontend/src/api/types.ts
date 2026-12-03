// Mirrors backend/app/contracts.py and backend/app/persistence/models.py.
// Keep these in sync with the Pydantic models; do not add fields the backend
// does not send.

export type Depth = 'shallow' | 'medium' | 'deep'

export interface ResearchConstraints {
  domains: string[]
  sources: string[]
  start_date: string | null
  end_date: string | null
  aspects: string[]
}

export interface ResearchRequest {
  topic: string
  depth: Depth
  constraints: ResearchConstraints
  max_refinements: number
}

export interface SourceRecord {
  source_id: string
  url: string
  title: string
  retrieved_at: string
  snippet: string
  content: string
  metadata: Record<string, string>
}

export interface EvidenceChunk {
  evidence_id: string
  source_id: string
  source_url: string
  source_title: string
  chunk_index: number
  run_id: string
  branch_id: string | null
  text: string
  locator: string | null
}

export interface ResearchFinding {
  finding_id: string
  claim: string
  evidence_ids: string[]
  source_ids: string[]
  relevance_score: number
  confidence_score: number
}

export interface Citation {
  source_id: string
  url: string
  title: string
  locator: string | null
}

export interface CriticResult {
  decision: 'accept' | 'revise'
  evidence_coverage: number
  source_quality: number
  unsupported_claims: string[]
  missing_aspects: string[]
  issues: string[]
}

export interface KnowledgeNode {
  node_id: string
  parent_id: string | null
  title: string
  insight: string
  children: KnowledgeNode[]
  source_ids: string[]
  citations: Citation[]
  relevance_score: number
  confidence_score: number
}

export interface KnowledgeTree {
  topic: string
  root: KnowledgeNode
}

export type SessionStatus =
  | 'created'
  | 'running'
  | 'completed'
  | 'failed'
  | 'expanding'
  | 'cancelled'

export type ExpansionStatus = 'completed' | 'no_new_findings' | 'failed'

export interface BranchExpansionRecord {
  expansion_id: string
  node_id: string
  instructions: string | null
  status: ExpansionStatus
  started_at: string
  completed_at: string | null
  web_research: boolean
  added_node_ids: string[]
  new_source_ids: string[]
  refinement_iterations: number
  warnings: string[]
  error: string | null
}

export interface ResearchSession {
  session_id: string
  request: ResearchRequest
  /** Optional display name set by the user (rename); never replaces the topic. */
  title: string | null
  status: SessionStatus
  created_at: string
  updated_at: string
  started_at: string | null
  completed_at: string | null
  sources: SourceRecord[]
  evidence: EvidenceChunk[]
  final_synthesis: ResearchFinding[]
  citations: Citation[]
  tree: KnowledgeTree | null
  errors: string[]
  expansions: BranchExpansionRecord[]
  completion_metadata: Record<string, string | number | boolean>
  research_metadata: Record<string, unknown>
}

export interface BranchExpansionRequest {
  session_id: string
  node_id: string
  instructions?: string | null
  max_refinements?: number
}

export interface BranchExpansionResponse {
  session_id: string
  node_id: string
  status: ExpansionStatus | 'duplicate'
  expansion: BranchExpansionRecord
  critic: CriticResult | null
  session: ResearchSession
}

// --- SSE contract: POST /api/research/stream ---------------------------------
// Every frame is `event: <type>` + `data: {"event_type": <type>, "data": {...}}`.

export type StreamEvent =
  | { event_type: 'session_started'; data: { session_id: string } }
  | {
      event_type: 'research_progress'
      data: { session_id: string; source_count: number; evidence_count: number; pass?: number; depth?: Depth }
    }
  | {
      event_type: 'synthesis_progress'
      data: { session_id: string; finding_count: number; pass?: number }
    }
  | {
      event_type: 'critic_progress'
      data: {
        session_id: string
        decision: 'accept' | 'revise'
        refinement_iterations: number
        pass?: number
        will_refine?: boolean
        focus?: string[]
      }
    }
  | { event_type: 'tree_update'; data: { session_id: string; tree: KnowledgeTree } }
  | { event_type: 'completed'; data: { session_id: string; result_ref: string } }
  | { event_type: 'failed'; data: { session_id: string; error: string } }
  | { event_type: 'cancelled'; data: { session_id: string } }
  | {
      // In-node Researcher progress (real counts, emitted while the node runs).
      event_type: 'research_activity'
      data: ResearchActivity
    }

export type ResearchActivity =
  | { session_id: string; stage: 'search'; total: number }
  | { session_id: string; stage: 'fetch'; done: number; total: number; passages: number }
  | { session_id: string; stage: 'embed'; done: number; total: number }
  | { session_id: string; stage: 'cache'; reused: number; total: number }

export type StreamEventType = StreamEvent['event_type']
