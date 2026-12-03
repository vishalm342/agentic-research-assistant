import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  GitBranch,
  Layers,
  ListTree,
  Menu,
  Network,
  PanelRight,
  RefreshCw,
  RotateCcw,
  Search,
  SearchX,
  Sparkles,
  Square,
  StopCircle,
  XCircle,
} from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import type { ResearchSession } from '../api/types'
import { duration, plural, relativeTime } from '../lib/format'
import { sessionTitle } from '../lib/status'
import { treeStats } from '../lib/tree'
import { useWorkspace, type LiveRun } from '../state/workspace'
import { MindMap } from './MindMap'
import { OutlineView } from './OutlineView'
import { EmptyState, Spinner, StatusBadge } from './ui'

export type TreeMode = 'map' | 'outline'

const EMPTY: Set<string> = new Set()

function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [active])
  return now
}

function researcherDetail(live?: LiveRun) {
  const p = live?.progress
  if (p && live?.phase === 'streaming' && live.stage === 'research') {
    if (p.stage === 'search') return `${plural(p.total, 'source')} found`
    if (p.stage === 'fetch') return `reading ${p.done}/${p.total} pages`
    return `embedding ${p.done}/${p.total} passages`
  }
  if (live && (live.sources || live.evidence)) {
    return `${plural(live.sources, 'source')} · ${plural(live.evidence, 'passage')}`
  }
  return undefined
}

function RunStages({ session, live }: { session: ResearchSession; live?: LiveRun }) {
  const { activityFor } = useWorkspace()
  const kinds = new Set(activityFor(session).map((a) => a.kind))
  const streaming = live?.phase === 'streaming'
  const stages: { key: string; name: string; icon: ReactNode; done: boolean; detail?: string }[] = [
    {
      key: 'research',
      name: 'Researcher',
      icon: <Search size={14} />,
      done: kinds.has('synthesis') || kinds.has('critic') || kinds.has('tree'),
      detail: researcherDetail(live),
    },
    {
      key: 'synthesis',
      name: 'Synthesizer',
      icon: <Sparkles size={14} />,
      done: kinds.has('critic') || kinds.has('tree'),
      detail: live?.findings ? plural(live.findings, 'finding') : undefined,
    },
    {
      key: 'critic',
      name: 'Critic',
      icon: <CheckCircle2 size={14} />,
      done: kinds.has('tree'),
      detail: live?.critic ? `${live.critic} · ${plural(live.refinements, 'refinement')}` : undefined,
    },
    { key: 'organizer', name: 'Knowledge organizer', icon: <Network size={14} />, done: kinds.has('tree') },
  ]
  // While streaming, the backend's event order says which node is running now
  // (a Critic "revise" sends the run back to the Researcher). History-based
  // `done` flags are only right once the run has finished.
  const liveIndex = streaming ? stages.findIndex((s) => s.key === live!.stage) : -1
  if (liveIndex !== -1) {
    stages.forEach((s, index) => {
      s.done = index < liveIndex
    })
  }
  const activeIndex = liveIndex !== -1 ? liveIndex : stages.findIndex((s) => !s.done)

  return (
    <div className="stages">
      <header>
        <h2>Building the knowledge tree</h2>
        <p>
          Each step below is marked from events sent by the backend. Embedding passages with a
          local model can take several minutes; the counts update as batches finish.
        </p>
      </header>
      <ol className="stage-list" aria-label="Agent stages">
        {stages.map((stage, index) => {
          const state = stage.done
            ? 'done'
            : streaming && index === activeIndex
              ? 'active'
              : 'pending'
          return (
            <li key={stage.key} className="stage" data-state={state}>
              <span className="stage-icon">
                {state === 'done' ? (
                  <CheckCircle2 size={16} />
                ) : state === 'active' ? (
                  <Spinner />
                ) : (
                  <Circle size={14} />
                )}
              </span>
              <span className="stage-name">{stage.name}</span>
              <span className="stage-detail">{stage.detail ?? (state === 'active' ? 'running' : '')}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

function StatusStrip({ session, live }: { session: ResearchSession; live?: LiveRun }) {
  const streaming = live?.phase === 'streaming'
  const now = useNow(streaming)
  const stats = treeStats(session.tree)
  const items: [string, ReactNode][] = streaming
    ? [
        ['Sources', live!.sources],
        ['Passages', live!.evidence],
        ['Findings', live!.findings],
        ['Refinements', live!.refinements],
      ]
    : [
        ['Sources', session.sources.length],
        ['Passages', session.evidence.length],
        ['Findings', stats.findings],
        ['Expansions', session.expansions.length],
      ]
  const elapsed = streaming
    ? duration(session.started_at, new Date(now).toISOString())
    : duration(session.started_at, session.completed_at)
  return (
    <footer className="strip" aria-label="Session statistics">
      {items.map(([label, value]) => (
        <span className="strip-item" key={label}>
          {label} <b>{value}</b>
        </span>
      ))}
      {live?.critic && (
        <span className="strip-item">
          Critic <b>{live.critic}</b>
        </span>
      )}
      <span className="strip-spacer" />
      {elapsed && (
        <span className="strip-item">
          {streaming ? 'Elapsed' : 'Run time'} <b>{elapsed}</b>
        </span>
      )}
      <span className="strip-item">
        Updated <b>{relativeTime(session.updated_at)}</b>
      </span>
    </footer>
  )
}

export function SessionView({
  mode,
  onMode,
  onOpenSidebar,
  onToggleInspector,
  inspectorOpen,
  onRetry,
}: {
  mode: TreeMode
  onMode: (mode: TreeMode) => void
  onOpenSidebar: () => void
  onToggleInspector: () => void
  inspectorOpen: boolean
  onRetry: (topic: string) => void
}) {
  const { state, selected, refreshSession, selectNode, stopResearch } = useWorkspace()
  const [stopping, setStopping] = useState<string | null>(null)
  const id = state.selectedId
  const load = id ? state.sessionLoad[id] : undefined
  const live = id ? state.live[id] : undefined
  // Collapse state is per session; switching sessions starts fully expanded.
  const [collapseState, setCollapseState] = useState<{ id: string | null; set: Set<string> }>({
    id,
    set: new Set(),
  })
  const collapsed = collapseState.id === id ? collapseState.set : EMPTY

  const freshIds = useMemo(() => new Set(id ? (state.freshNodes[id] ?? []) : []), [id, state.freshNodes])

  const header = (session: ResearchSession | null, title: string) => {
    const streaming = live?.phase === 'streaming'
    const constraints = session
      ? session.request.constraints.domains.length +
        session.request.constraints.sources.length +
        session.request.constraints.aspects.length +
        (session.request.constraints.start_date ? 1 : 0) +
        (session.request.constraints.end_date ? 1 : 0)
      : 0
    return (
      <header className="main-head">
        <button className="icon-btn mobile-only" onClick={onOpenSidebar} aria-label="Open sessions">
          <Menu size={17} />
        </button>
        <div className="main-title">
          <h1 title={title}>{title}</h1>
          {session && (
            <div className="main-sub">
              <StatusBadge
                status={
                  live?.phase === 'disconnected'
                    ? 'disconnected'
                    : streaming
                      ? 'running'
                      : session.status
                }
              />
              <span>{relativeTime(session.created_at)}</span>
              <span className="sep hide-xs">·</span>
              <span className="hide-xs">{session.request.depth} depth</span>
              {constraints > 0 && (
                <>
                  <span className="sep hide-xs">·</span>
                  <span className="hide-xs">{plural(constraints, 'constraint')}</span>
                </>
              )}
            </div>
          )}
        </div>
        <div className="head-tools">
          {session &&
            (streaming || session.status === 'running' || session.status === 'created') &&
            live?.phase !== 'cancelled' && (
              <button
                className="btn btn-secondary btn-sm btn-stop"
                disabled={stopping === session.session_id}
                onClick={async () => {
                  setStopping(session.session_id)
                  await stopResearch(session.session_id)
                  setStopping(null)
                }}
                title="Stop this research run"
              >
                {stopping === session.session_id ? <Spinner small /> : <Square size={11} fill="currentColor" />}
                <span className="hide-xs">Stop</span>
              </button>
            )}
          {session?.tree && (
            <div className="segmented" role="tablist" aria-label="Tree view">
              <button role="tab" aria-selected={mode === 'map'} onClick={() => onMode('map')}>
                <GitBranch size={13} />
                <span className="hide-xs">Map</span>
              </button>
              <button role="tab" aria-selected={mode === 'outline'} onClick={() => onMode('outline')}>
                <ListTree size={13} />
                <span className="hide-xs">Outline</span>
              </button>
            </div>
          )}
          {session && !streaming && (
            <button
              className="icon-btn"
              onClick={() => void refreshSession(session.session_id)}
              aria-label="Reload session from server"
              title="Reload session"
              disabled={load?.status === 'loading'}
            >
              {load?.status === 'loading' ? <Spinner small /> : <RefreshCw size={15} />}
            </button>
          )}
          <button
            className="icon-btn"
            onClick={onToggleInspector}
            aria-pressed={inspectorOpen}
            aria-label="Toggle inspector"
            title="Inspector"
          >
            <PanelRight size={16} />
          </button>
        </div>
      </header>
    )
  }

  if (!id) return null

  if (!selected) {
    return (
      <main className="panel main">
        {header(null, load?.status === 'error' ? 'Session unavailable' : 'Loading session…')}
        <div className="main-body">
          {load?.status === 'error' ? (
            <EmptyState
              icon={<SearchX size={18} />}
              title="This session could not be loaded"
              action={
                <button className="btn btn-secondary" onClick={() => void refreshSession(id)}>
                  <RotateCcw size={14} /> Try again
                </button>
              }
            >
              {load.error}
            </EmptyState>
          ) : (
            <div className="stages" aria-busy="true">
              <div className="skeleton" style={{ height: 18, width: '60%' }} />
              <div className="skeleton" style={{ height: 160 }} />
            </div>
          )}
        </div>
      </main>
    )
  }

  const session = selected
  const tree = session.tree
  const streaming = live?.phase === 'streaming'
  const remoteRunning = !live && (session.status === 'running' || session.status === 'created')
  const failed = session.status === 'failed'
  const cancelled = session.status === 'cancelled'
  const sparse = Boolean(tree && tree.root.children.length === 0 && session.status === 'completed')
  const job = state.expansions[session.session_id]
  const selectedNode = state.selectedNode[session.session_id] ?? null

  const treeProps = tree
    ? {
        tree,
        sourceCount: session.sources.length || new Set(tree.root.source_ids).size,
        selectedId: selectedNode,
        onSelect: (nodeId: string) => selectNode(session.session_id, nodeId),
        collapsed,
        onToggle: (nodeId: string) =>
          setCollapseState((prev) => {
            const next = new Set(prev.id === id ? prev.set : EMPTY)
            if (next.has(nodeId)) next.delete(nodeId)
            else next.add(nodeId)
            return { id, set: next }
          }),
        freshIds,
        workingId: job?.nodeId ?? null,
      }
    : null

  return (
    <main className="panel main">
      {header(session, sessionTitle(session))}
      {remoteRunning && (
        <div className="banner" data-tone="info" role="status">
          <Spinner small />
          <div className="banner-body">
            <strong>This run is still in progress on the server.</strong> Live events are streamed
            only to the tab that started it. Reload to check for the finished tree.
          </div>
          <button className="btn btn-secondary btn-sm" onClick={() => void refreshSession(session.session_id)}>
            Reload
          </button>
        </div>
      )}
      {live?.phase === 'disconnected' && (
        <div className="banner" data-tone="warning" role="status">
          <AlertTriangle size={15} />
          <div className="banner-body">
            <strong>The live stream closed before completion.</strong>{' '}
            {live.error ?? 'The run may still finish on the server.'}
          </div>
          <button className="btn btn-secondary btn-sm" onClick={() => void refreshSession(session.session_id)}>
            Reload
          </button>
        </div>
      )}
      {sparse && (
        <div className="banner" data-tone="warning" role="status">
          <AlertTriangle size={15} />
          <div className="banner-body">
            <strong>No grounded findings.</strong> The retrieved sources did not support any claims.
            Try a broader topic or fewer constraints.
          </div>
        </div>
      )}
      <div className="main-body">
        {cancelled && !tree ? (
          <EmptyState
            icon={<StopCircle size={18} />}
            title="Research stopped"
            action={
              <button className="btn btn-secondary" onClick={() => onRetry(session.request.topic)}>
                <RotateCcw size={14} /> Run this topic again
              </button>
            }
          >
            This run was stopped before the knowledge tree was built, so no findings were saved.
            You can delete it from the sidebar or start again.
          </EmptyState>
        ) : failed && !tree ? (
          <EmptyState
            icon={<XCircle size={18} />}
            title="Research failed"
            action={
              <button className="btn btn-secondary" onClick={() => onRetry(session.request.topic)}>
                <RotateCcw size={14} /> Retry this topic
              </button>
            }
          >
            {session.errors.length ? session.errors.join(' · ') : 'The workflow stopped before producing a tree.'}{' '}
            No partial results were saved.
          </EmptyState>
        ) : tree && treeProps ? (
          mode === 'map' ? (
            <MindMap {...treeProps} />
          ) : (
            <OutlineView {...treeProps} />
          )
        ) : streaming || remoteRunning || live?.phase === 'disconnected' ? (
          <RunStages session={session} live={live} />
        ) : (
          <EmptyState icon={<Layers size={18} />} title="No knowledge tree">
            This session has no saved tree.
          </EmptyState>
        )}
      </div>
      <StatusStrip session={session} live={live} />
    </main>
  )
}

