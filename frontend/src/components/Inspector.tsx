import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  CircleDot,
  FileSearch,
  GitBranch,
  GitBranchPlus,
  Layers,
  Network,
  Radio,
  Search,
  Send,
  Sparkles,
  X,
  XCircle,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import type { EvidenceChunk, KnowledgeNode, ResearchSession, SourceRecord } from '../api/types'
import { clockTime, plural, relativeTime, shortDate } from '../lib/format'
import { findNode, groundingFor, hostname, nodeKind, pathTo } from '../lib/tree'
import type { ActivityEntry, ActivityKind } from '../state/activity'
import { useWorkspace, type LiveRun } from '../state/workspace'
import { EmptyState, Meter, SourceAvatar, Spinner } from './ui'

type Tab = 'evidence' | 'activity'

const ACTIVITY_ICON: Record<ActivityKind, ReactNode> = {
  request: <Send size={12} />,
  session: <CircleDot size={12} />,
  research: <Search size={12} />,
  synthesis: <Sparkles size={12} />,
  critic: <CheckCircle2 size={12} />,
  tree: <Network size={12} />,
  completed: <CheckCircle2 size={12} />,
  failed: <XCircle size={12} />,
  expand: <GitBranchPlus size={12} />,
  'expand-result': <GitBranch size={12} />,
  warning: <AlertTriangle size={12} />,
}

function EvidenceCard({ chunk }: { chunk: EvidenceChunk }) {
  const [open, setOpen] = useState(false)
  const long = chunk.text.length > 320
  return (
    <article className="evidence-card">
      <div className="ev-head">
        <span className="ev-title" title={chunk.source_title}>
          {chunk.source_title}
        </span>
      </div>
      <p className="ev-excerpt" data-open={open}>
        “{chunk.text}”
      </p>
      <div className="ev-foot">
        <span className="chip" title="Source domain">
          {hostname(chunk.source_url)}
        </span>
        {chunk.locator && (
          <span className="chip mono" title="Passage location in the extracted page text">
            {chunk.locator.replace('characters ', 'chars ')}
          </span>
        )}
        {chunk.branch_id && (
          <span className="chip" title="Retrieved during a branch expansion">
            branch evidence
          </span>
        )}
        <span style={{ flex: 1 }} />
        {long && (
          <button className="text-btn" onClick={() => setOpen((v) => !v)}>
            {open ? 'Less' : 'Full passage'}
          </button>
        )}
        <a className="link-out" href={chunk.source_url} target="_blank" rel="noopener noreferrer">
          Open source <ArrowUpRight size={12} />
        </a>
      </div>
    </article>
  )
}

function SourceRow({ source }: { source: SourceRecord }) {
  const host = hostname(source.url)
  return (
    <a className="source-row" href={source.url} target="_blank" rel="noopener noreferrer">
      <SourceAvatar host={host} />
      <span className="source-main">
        <span className="source-title" title={source.title}>
          {source.title}
        </span>
        <span className="source-host">
          <span>{host}</span>
          <span aria-hidden>·</span>
          <span title={source.retrieved_at}>retrieved {shortDate(source.retrieved_at)}</span>
          <ArrowUpRight size={12} style={{ marginLeft: 'auto', flex: 'none' }} />
        </span>
        {source.snippet && <span className="source-snippet">{source.snippet}</span>}
      </span>
    </a>
  )
}

function DeepenForm({
  session,
  node,
  busyReason,
}: {
  session: ResearchSession
  node: KnowledgeNode
  busyReason: string | null
}) {
  const { expandNode, state } = useWorkspace()
  const job = state.expansions[session.session_id]
  const [open, setOpen] = useState(false)
  const [instructions, setInstructions] = useState('')
  const [refinements, setRefinements] = useState(1)
  const trimmed = instructions.trim()
  const invalid = trimmed.length > 0 && trimmed.length < 3

  if (job) {
    const target = job.nodeId === node.node_id
    return (
      <div className="working" role="status">
        <Spinner />
        <div>
          <strong>{target ? 'Researching this branch' : 'Another branch is being deepened'}</strong>
          {target
            ? 'Arbor reuses indexed evidence first and searches the web only when needed. The tree updates when the backend responds; local models can take several minutes.'
            : `“${job.label}” is being expanded. One expansion runs per session at a time.`}
          <div className="muted" style={{ marginTop: 4, fontSize: 11.5 }}>
            Started {clockTime(job.startedAt)}
          </div>
        </div>
      </div>
    )
  }

  if (!open) {
    return (
      <div className="ins-actions">
        <button
          className="btn btn-primary"
          disabled={Boolean(busyReason)}
          title={busyReason ?? 'Research this node more deeply and merge results into the tree'}
          onClick={() => setOpen(true)}
        >
          <GitBranchPlus size={15} />
          Deepen this branch
        </button>
        {busyReason && <span className="note" style={{ alignSelf: 'center' }}>{busyReason}</span>}
      </div>
    )
  }

  return (
    <form
      className="deepen"
      onSubmit={(e) => {
        e.preventDefault()
        if (invalid) return
        void expandNode(session.session_id, node.node_id, trimmed || null, refinements)
      }}
    >
      <label className="field-label" htmlFor="deepen-focus">
        Focus for this branch <span className="muted">(optional)</span>
      </label>
      <textarea
        id="deepen-focus"
        autoFocus
        maxLength={300}
        value={instructions}
        onChange={(e) => setInstructions(e.target.value)}
        placeholder="e.g. failure modes in production, recent benchmarks"
      />
      {invalid && <span className="field-error">Use at least 3 characters or leave it empty.</span>}
      <div className="deepen-row">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span className="field-label" id="deepen-ref">
            Refinements
          </span>
          <div className="segmented" role="radiogroup" aria-labelledby="deepen-ref">
            {[0, 1, 2, 3].map((n) => (
              <button
                type="button"
                key={n}
                role="radio"
                aria-checked={refinements === n}
                onClick={() => setRefinements(n)}
              >
                {n}
              </button>
            ))}
          </div>
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={invalid}>
            Deepen branch
          </button>
        </div>
      </div>
      <span className="field-hint">
        New findings are added under this node. The rest of the tree is not modified.
      </span>
    </form>
  )
}

function EvidenceTab({ session, live }: { session: ResearchSession; live?: LiveRun }) {
  const { state, selectNode } = useWorkspace()
  const tree = session.tree
  const nodeId = state.selectedNode[session.session_id] ?? null
  const node = findNode(tree, nodeId)

  if (!tree) {
    return (
      <EmptyState icon={<Layers size={18} />} title="No tree yet">
        Findings and their evidence appear here once the organizer builds the knowledge tree.
      </EmptyState>
    )
  }
  if (!node) {
    return (
      <EmptyState icon={<FileSearch size={18} />} title="Select a node to inspect">
        Click any finding in the tree to see its insight, scores, the exact evidence passages it
        cites, and links to the original sources.
      </EmptyState>
    )
  }

  const kind = nodeKind(node)
  const path = pathTo(tree, node.node_id)
  const grounding = groundingFor(session, node)
  const citedOnly = node.citations.filter(
    (c) => !grounding.sources.some((s) => s.source_id === c.source_id),
  )
  const streaming = live?.phase === 'streaming'
  const job = state.expansions[session.session_id]
  const busyReason =
    session.status === 'failed' || session.status === 'cancelled'
      ? `Unavailable for a ${session.status === 'failed' ? 'failed' : 'stopped'} session.`
      : streaming || session.status === 'running' || session.status === 'created'
        ? 'Available once research completes.'
        : session.status === 'expanding' && !job
          ? 'Another expansion is running on the server.'
          : null

  return (
    <>
      <section className="ins-section">
        <div className="crumbs" aria-label="Node path">
          {path.slice(0, -1).map((ancestor) => (
            <span key={ancestor.node_id} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
              <button onClick={() => selectNode(session.session_id, ancestor.node_id)}>
                {ancestor.parent_id === null ? tree.topic : ancestor.title}
              </button>
              <ChevronRight size={11} />
            </span>
          ))}
          <span className="kind-tag">
            {kind === 'root' ? 'Topic' : kind === 'branch' ? 'Branch finding' : 'Finding'}
          </span>
        </div>
        <p className="insight">{kind === 'root' ? tree.topic : node.insight}</p>
        {kind === 'root' && <p className="note">{node.insight}</p>}
        <div className="scores">
          <Meter label="Relevance" value={node.relevance_score} kind="relevance" />
          <Meter label="Confidence" value={node.confidence_score} kind="confidence" />
        </div>
        <span className="field-hint">
          {kind === 'root'
            ? 'Root confidence is the average of its direct findings.'
            : 'Scores are reported by the synthesis model for this finding.'}
          {node.children.length > 0 && ` · ${plural(node.children.length, 'sub-finding')}`}
        </span>
        <DeepenForm key={node.node_id} session={session} node={node} busyReason={busyReason} />
      </section>

      {kind !== 'root' && (
        <section className="ins-section">
          <div className="ins-label">
            <span>Evidence passages</span>
            <span className="mono">{grounding.evidence.length}</span>
          </div>
          {grounding.evidence.length ? (
            grounding.evidence.map((chunk) => <EvidenceCard key={chunk.evidence_id} chunk={chunk} />)
          ) : (
            <p className="note">
              {streaming
                ? 'Evidence passages load when the run completes and the saved session is fetched.'
                : grounding.finding
                  ? 'The passages referenced by this finding are not present in the saved session.'
                  : 'No evidence passages are linked to this node in the saved session.'}
            </p>
          )}
        </section>
      )}

      <section className="ins-section">
        <div className="ins-label">
          <span>{kind === 'root' ? 'All sources' : 'Cited sources'}</span>
          <span className="mono">
            {kind === 'root' ? session.sources.length : grounding.sources.length + citedOnly.length}
          </span>
        </div>
        {kind === 'root' ? (
          session.sources.length ? (
            session.sources.map((source) => <SourceRow key={source.source_id} source={source} />)
          ) : (
            <p className="note">
              {streaming ? 'Sources appear when the run completes.' : 'No sources were retrieved.'}
            </p>
          )
        ) : grounding.sources.length || citedOnly.length ? (
          <>
            {grounding.sources.map((source) => (
              <SourceRow key={source.source_id} source={source} />
            ))}
            {citedOnly.map((citation) => (
              <a
                key={citation.source_id}
                className="source-row"
                href={citation.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                <SourceAvatar host={hostname(citation.url)} />
                <span className="source-main">
                  <span className="source-title">{citation.title}</span>
                  <span className="source-host">
                    <span>{hostname(citation.url)}</span>
                    <ArrowUpRight size={12} style={{ marginLeft: 'auto' }} />
                  </span>
                </span>
              </a>
            ))}
          </>
        ) : (
          <EmptyState icon={<BookOpen size={18} />} title="No citations on this node">
            The backend did not attach any source to this finding.
          </EmptyState>
        )}
      </section>
    </>
  )
}

function ActivityTab({ session, live }: { session: ResearchSession; live?: LiveRun }) {
  const { activityFor, state } = useWorkspace()
  const items: ActivityEntry[] = activityFor(session)
  const job = state.expansions[session.session_id]
  return (
    <section className="ins-section">
      {!live && (
        <p className="note">
          Reconstructed from the saved session record. Live agent events are shown only for runs
          started in this browser tab.
        </p>
      )}
      <ol className="timeline">
        {items.map((item) => (
          <li className="tl-item" key={item.id} data-tone={item.tone}>
            <span className="tl-icon">{ACTIVITY_ICON[item.kind]}</span>
            <div className="tl-body">
              <div className="tl-top">
                <span className="tl-title">{item.title}</span>
                <time className="tl-time" dateTime={item.at} title={item.at}>
                  {item.origin === 'live' ? clockTime(item.at) : relativeTime(item.at)}
                </time>
              </div>
              {item.detail && <span className="tl-detail">{item.detail}</span>}
            </div>
          </li>
        ))}
        {(live?.phase === 'streaming' || job) && (
          <li className="tl-item">
            <span className="tl-icon">
              <Spinner small />
            </span>
            <div className="tl-body">
              <span className="tl-title muted">
                {job ? 'Waiting for branch expansion…' : 'Waiting for the next event…'}
              </span>
            </div>
          </li>
        )}
      </ol>
    </section>
  )
}

export function Inspector({
  session,
  live,
  onClose,
  tab,
  onTab,
}: {
  session: ResearchSession | null
  live?: LiveRun
  onClose: () => void
  tab: Tab
  onTab: (tab: Tab) => void
}) {
  const { activityFor } = useWorkspace()
  const count = session ? activityFor(session).length : 0
  return (
    <aside className="panel inspector" aria-label="Inspector">
      <div className="inspector-head">
        <div className="tabs" role="tablist">
          <button
            role="tab"
            className="tab"
            aria-selected={tab === 'evidence'}
            onClick={() => onTab('evidence')}
          >
            <BookOpen size={14} /> Evidence
          </button>
          <button
            role="tab"
            className="tab"
            aria-selected={tab === 'activity'}
            onClick={() => onTab('activity')}
          >
            {live?.phase === 'streaming' ? <Radio size={14} /> : <Activity size={14} />} Activity
            {count > 0 && <span className="count">{count}</span>}
          </button>
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Close inspector">
          <X size={16} />
        </button>
      </div>
      <div className="inspector-body" role="tabpanel">
        {!session ? (
          <EmptyState icon={<FileSearch size={18} />} title="Nothing selected">
            Open a session to inspect its findings, evidence, and activity.
          </EmptyState>
        ) : tab === 'evidence' ? (
          <EvidenceTab session={session} live={live} />
        ) : (
          <ActivityTab session={session} live={live} />
        )}
      </div>
    </aside>
  )
}
