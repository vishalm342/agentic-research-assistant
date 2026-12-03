/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  type ReactNode,
} from 'react'
import { api, ApiError } from '../api/client'
import type {
  BranchExpansionResponse,
  ResearchRequest,
  ResearchSession,
  StreamEvent,
} from '../api/types'
import { findNode } from '../lib/tree'
import {
  activityFromEvent,
  activityFromRecord,
  appendActivity,
  entry,
  expansionActivity,
  liveStageAfter,
  type ActivityEntry,
  type LiveStage,
} from './activity'

export type LivePhase = 'streaming' | 'completed' | 'failed' | 'disconnected' | 'cancelled'

export interface LiveRun {
  phase: LivePhase
  error?: string
  sources: number
  evidence: number
  findings: number
  refinements: number
  critic?: 'accept' | 'revise'
  /** Graph node running now, derived from the backend's event order. */
  stage: LiveStage
  /** Latest in-node Researcher progress, straight from the backend. */
  progress?: { stage: 'search' | 'fetch' | 'embed'; done: number; total: number }
}

export interface ExpansionJob {
  nodeId: string
  label: string
  instructions: string | null
  startedAt: string
}

export interface Notice {
  id: string
  tone: 'success' | 'warning' | 'danger' | 'info'
  title: string
  detail?: string
}

export type BackendState = 'unknown' | 'ready' | 'unavailable'

interface State {
  sessions: Record<string, ResearchSession>
  order: string[]
  listStatus: 'idle' | 'loading' | 'ready' | 'error'
  listError?: string
  selectedId: string | null
  view: 'composer' | 'session'
  sessionLoad: Record<string, { status: 'loading' | 'error'; error?: string }>
  live: Record<string, LiveRun>
  activity: Record<string, ActivityEntry[]>
  selectedNode: Record<string, string | null>
  expansions: Record<string, ExpansionJob | undefined>
  freshNodes: Record<string, string[]>
  notices: Notice[]
  backend: BackendState
}

type Action =
  | { type: 'list/loading' }
  | { type: 'list/loaded'; sessions: ResearchSession[] }
  | { type: 'list/error'; error: string }
  | { type: 'session/loading'; id: string }
  | { type: 'session/loaded'; session: ResearchSession }
  | { type: 'session/error'; id: string; error: string }
  | { type: 'select'; id: string | null }
  | { type: 'view'; view: State['view'] }
  | { type: 'stream/started'; session: ResearchSession; activity: ActivityEntry[] }
  | { type: 'stream/event'; id: string; event: StreamEvent }
  | { type: 'stream/closed'; id: string; error?: string }
  | { type: 'run/stopped'; session: ResearchSession }
  | { type: 'session/title'; id: string; title: string | null }
  | { type: 'session/removed'; id: string }
  | { type: 'node/select'; sessionId: string; nodeId: string | null }
  | { type: 'expand/start'; sessionId: string; job: ExpansionJob }
  | {
      type: 'expand/done'
      sessionId: string
      response: BranchExpansionResponse
      label: string
    }
  | { type: 'expand/failed'; sessionId: string; error: string; label: string }
  | { type: 'notice/push'; notice: Notice }
  | { type: 'notice/dismiss'; id: string }
  | { type: 'backend'; state: BackendState }

const initial: State = {
  sessions: {},
  order: [],
  listStatus: 'idle',
  selectedId: null,
  view: 'composer',
  sessionLoad: {},
  live: {},
  activity: {},
  selectedNode: {},
  expansions: {},
  freshNodes: {},
  notices: [],
  backend: 'unknown',
}

function upsertOrder(order: string[], id: string) {
  return order.includes(id) ? order : [id, ...order]
}

function withoutKey<T>(record: Record<string, T>, key: string) {
  const copy = { ...record }
  delete copy[key]
  return copy
}

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case 'list/loading':
      return { ...state, listStatus: 'loading', listError: undefined }
    case 'list/loaded': {
      const sessions = { ...state.sessions }
      for (const session of action.sessions) {
        // Never let a list snapshot overwrite a run this tab is streaming.
        if (state.live[session.session_id]?.phase === 'streaming') continue
        sessions[session.session_id] = session
      }
      const listed = action.sessions.map((s) => s.session_id)
      const localOnly = state.order.filter((id) => !listed.includes(id))
      return {
        ...state,
        sessions,
        order: [...localOnly, ...listed],
        listStatus: 'ready',
      }
    }
    case 'list/error':
      return { ...state, listStatus: 'error', listError: action.error }
    case 'session/loading':
      return {
        ...state,
        sessionLoad: { ...state.sessionLoad, [action.id]: { status: 'loading' } },
      }
    case 'session/loaded':
      return {
        ...state,
        sessions: { ...state.sessions, [action.session.session_id]: action.session },
        order: upsertOrder(state.order, action.session.session_id),
        sessionLoad: withoutKey(state.sessionLoad, action.session.session_id),
      }
    case 'session/error':
      return {
        ...state,
        sessionLoad: {
          ...state.sessionLoad,
          [action.id]: { status: 'error', error: action.error },
        },
      }
    case 'select':
      return {
        ...state,
        selectedId: action.id,
        view: action.id ? 'session' : 'composer',
      }
    case 'view':
      return { ...state, view: action.view }
    case 'stream/started': {
      const id = action.session.session_id
      return {
        ...state,
        sessions: { ...state.sessions, [id]: action.session },
        order: upsertOrder(state.order, id),
        selectedId: id,
        view: 'session',
        live: {
          ...state.live,
          [id]: {
            phase: 'streaming',
            stage: 'research',
            sources: 0,
            evidence: 0,
            findings: 0,
            refinements: 0,
          },
        },
        activity: { ...state.activity, [id]: action.activity },
      }
    }
    case 'stream/event': {
      const { id, event } = action
      const run = state.live[id]
      const session = state.sessions[id]
      if (!run || !session) return state
      const nextRun: LiveRun = { ...run, stage: liveStageAfter(run.stage, event) }
      let nextSession = session
      switch (event.event_type) {
        case 'research_progress':
          nextRun.sources = event.data.source_count
          nextRun.evidence = event.data.evidence_count
          break
        case 'synthesis_progress':
          nextRun.findings = event.data.finding_count
          break
        case 'critic_progress':
          nextRun.critic = event.data.decision
          nextRun.refinements = event.data.refinement_iterations
          break
        case 'tree_update':
          nextSession = { ...session, tree: event.data.tree }
          break
        case 'completed':
          nextRun.phase = 'completed'
          nextSession = { ...session, status: 'completed' }
          break
        case 'failed':
          nextRun.phase = 'failed'
          nextRun.error = event.data.error
          nextSession = { ...session, status: 'failed', errors: [event.data.error] }
          break
        case 'research_activity': {
          const data = event.data
          if (data.stage === 'search') {
            nextRun.progress = { stage: 'search', done: data.total, total: data.total }
          } else if (data.stage === 'fetch' || data.stage === 'embed') {
            nextRun.progress = { stage: data.stage, done: data.done, total: data.total }
          }
          if (data.stage === 'fetch') nextRun.evidence = data.passages
          break
        }
        case 'cancelled':
          nextRun.phase = 'cancelled'
          nextSession = { ...session, status: 'cancelled' }
          break
        case 'session_started':
          break
      }
      return {
        ...state,
        live: { ...state.live, [id]: nextRun },
        sessions: { ...state.sessions, [id]: nextSession },
        activity: {
          ...state.activity,
          [id]: appendActivity(state.activity[id] ?? [], activityFromEvent(event)),
        },
      }
    }
    case 'stream/closed': {
      const run = state.live[action.id]
      if (!run || run.phase !== 'streaming') return state
      return {
        ...state,
        live: {
          ...state.live,
          [action.id]: { ...run, phase: 'disconnected', error: action.error },
        },
        activity: {
          ...state.activity,
          [action.id]: [
            ...(state.activity[action.id] ?? []),
            entry('warning', 'Stream disconnected', {
              detail:
                action.error ??
                'The connection closed before completion; the run may still be in progress on the server.',
              tone: 'warning',
            }),
          ],
        },
      }
    }
    case 'run/stopped': {
      const id = action.session.session_id
      const run = state.live[id]
      const already = state.activity[id]?.some((a) => a.title === 'Research stopped')
      return {
        ...state,
        sessions: {
          ...state.sessions,
          [id]: { ...(state.sessions[id] ?? action.session), ...action.session, tree: state.sessions[id]?.tree ?? action.session.tree },
        },
        live: run ? { ...state.live, [id]: { ...run, phase: 'cancelled' } } : state.live,
        activity:
          run && !already
            ? {
                ...state.activity,
                [id]: [
                  ...(state.activity[id] ?? []),
                  activityFromEvent({ event_type: 'cancelled', data: { session_id: id } }),
                ],
              }
            : state.activity,
      }
    }
    case 'session/title': {
      const current = state.sessions[action.id]
      if (!current) return state
      return {
        ...state,
        sessions: { ...state.sessions, [action.id]: { ...current, title: action.title } },
      }
    }
    case 'session/removed': {
      const id = action.id
      const selected = state.selectedId === id
      return {
        ...state,
        sessions: withoutKey(state.sessions, id),
        order: state.order.filter((x) => x !== id),
        live: withoutKey(state.live, id),
        activity: withoutKey(state.activity, id),
        selectedNode: withoutKey(state.selectedNode, id),
        freshNodes: withoutKey(state.freshNodes, id),
        sessionLoad: withoutKey(state.sessionLoad, id),
        selectedId: selected ? null : state.selectedId,
        view: selected ? 'composer' : state.view,
      }
    }
    case 'node/select':
      return {
        ...state,
        selectedNode: { ...state.selectedNode, [action.sessionId]: action.nodeId },
      }
    case 'expand/start': {
      const id = action.sessionId
      const hasLive = Boolean(state.live[id])
      return {
        ...state,
        expansions: { ...state.expansions, [id]: action.job },
        sessions: state.sessions[id]
          ? { ...state.sessions, [id]: { ...state.sessions[id], status: 'expanding' } }
          : state.sessions,
        activity: hasLive
          ? {
              ...state.activity,
              [id]: [
                ...(state.activity[id] ?? []),
                entry('expand', 'Deepening branch', {
                  detail: `“${action.job.label}”${
                    action.job.instructions ? ` — ${action.job.instructions}` : ''
                  }`,
                }),
              ],
            }
          : state.activity,
      }
    }
    case 'expand/done': {
      const id = action.sessionId
      const hasLive = Boolean(state.live[id])
      return {
        ...state,
        expansions: { ...state.expansions, [id]: undefined },
        sessions: { ...state.sessions, [id]: action.response.session },
        freshNodes: {
          ...state.freshNodes,
          [id]: action.response.expansion.added_node_ids,
        },
        activity: hasLive
          ? {
              ...state.activity,
              [id]: [
                ...(state.activity[id] ?? []),
                expansionActivity(action.response, action.label),
              ],
            }
          : state.activity,
      }
    }
    case 'expand/failed': {
      const id = action.sessionId
      const session = state.sessions[id]
      return {
        ...state,
        expansions: { ...state.expansions, [id]: undefined },
        sessions:
          session && session.status === 'expanding'
            ? { ...state.sessions, [id]: { ...session, status: 'completed' } }
            : state.sessions,
        activity: state.live[id]
          ? {
              ...state.activity,
              [id]: [
                ...(state.activity[id] ?? []),
                entry('expand-result', 'Branch expansion failed', {
                  detail: `“${action.label}”: ${action.error}`,
                  tone: 'danger',
                }),
              ],
            }
          : state.activity,
      }
    }
    case 'notice/push':
      return { ...state, notices: [...state.notices.slice(-3), action.notice] }
    case 'notice/dismiss':
      return { ...state, notices: state.notices.filter((n) => n.id !== action.id) }
    case 'backend':
      return { ...state, backend: action.state }
  }
}

function provisionalSession(id: string, request: ResearchRequest): ResearchSession {
  const now = new Date().toISOString()
  return {
    session_id: id,
    request,
    title: null,
    status: 'running',
    created_at: now,
    updated_at: now,
    started_at: now,
    completed_at: null,
    sources: [],
    evidence: [],
    final_synthesis: [],
    citations: [],
    tree: null,
    errors: [],
    expansions: [],
    completion_metadata: {},
    research_metadata: {},
  }
}

const message = (error: unknown) =>
  error instanceof Error ? error.message : 'Unexpected error'

interface WorkspaceApi {
  state: State
  selected: ResearchSession | null
  activityFor: (session: ResearchSession) => ActivityEntry[]
  refreshList: () => Promise<void>
  refreshSession: (id: string) => Promise<void>
  selectSession: (id: string | null) => void
  openComposer: () => void
  closeComposer: () => void
  startResearch: (request: ResearchRequest) => Promise<void>
  stopResearch: (sessionId: string) => Promise<void>
  renameSession: (sessionId: string, title: string) => Promise<boolean>
  deleteSession: (sessionId: string) => Promise<boolean>
  selectNode: (sessionId: string, nodeId: string | null) => void
  expandNode: (
    sessionId: string,
    nodeId: string,
    instructions: string | null,
    maxRefinements: number,
  ) => Promise<void>
  notify: (notice: Omit<Notice, 'id'>) => void
  dismissNotice: (id: string) => void
}

const WorkspaceContext = createContext<WorkspaceApi | null>(null)

const hashSession = () => {
  const match = window.location.hash.match(/^#\/s\/([\w-]+)/)
  return match ? match[1] : null
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, undefined, () => ({
    ...initial,
    selectedId: hashSession(),
    view: (hashSession() ? 'session' : 'composer') as State['view'],
  }))
  const streams = useRef(new Map<string, AbortController>())
  const stateRef = useRef(state)
  useLayoutEffect(() => {
    stateRef.current = state
  })

  const notify = useCallback((notice: Omit<Notice, 'id'>) => {
    const id = `n${Date.now()}${Math.random().toString(36).slice(2, 6)}`
    dispatch({ type: 'notice/push', notice: { ...notice, id } })
    window.setTimeout(() => dispatch({ type: 'notice/dismiss', id }), 6500)
  }, [])

  const refreshList = useCallback(async () => {
    dispatch({ type: 'list/loading' })
    try {
      dispatch({ type: 'list/loaded', sessions: await api.listSessions() })
    } catch (error) {
      dispatch({ type: 'list/error', error: message(error) })
    }
  }, [])

  const refreshSession = useCallback(async (id: string) => {
    dispatch({ type: 'session/loading', id })
    try {
      dispatch({ type: 'session/loaded', session: await api.getSession(id) })
    } catch (error) {
      dispatch({ type: 'session/error', id, error: message(error) })
    }
  }, [])

  const selectSession = useCallback(
    (id: string | null) => {
      dispatch({ type: 'select', id })
      if (id && !stateRef.current.sessions[id]) void refreshSession(id)
    },
    [refreshSession],
  )

  const startResearch = useCallback(
    async (request: ResearchRequest) => {
      const controller = new AbortController()
      let sessionId: string | null = null
      let terminal = false
      try {
        await api.streamResearch(
          request,
          (event) => {
            if (event.event_type === 'session_started') {
              sessionId = event.data.session_id
              streams.current.set(sessionId, controller)
              dispatch({
                type: 'stream/started',
                session: provisionalSession(sessionId, request),
                activity: [
                  entry('request', 'Research requested', {
                    detail: `“${request.topic}” · ${request.depth} depth`,
                  }),
                  activityFromEvent(event),
                ],
              })
              return
            }
            if (!sessionId) return
            if (
              event.event_type === 'completed' ||
              event.event_type === 'failed' ||
              event.event_type === 'cancelled'
            ) {
              terminal = true
            }
            dispatch({ type: 'stream/event', id: sessionId, event })
            if (event.event_type === 'completed') {
              const id = sessionId
              void api
                .getSession(id)
                .then((session) => dispatch({ type: 'session/loaded', session }))
                .catch((error) =>
                  notify({
                    tone: 'warning',
                    title: 'Completed, but the saved session could not be loaded',
                    detail: message(error),
                  }),
                )
            }
            if (event.event_type === 'failed') {
              notify({ tone: 'danger', title: 'Research failed', detail: event.data.error })
            }
          },
          controller.signal,
        )
        if (sessionId && !terminal) dispatch({ type: 'stream/closed', id: sessionId })
        if (!sessionId) throw new ApiError(0, 'The stream ended before a session started')
      } catch (error) {
        if (sessionId) {
          if (!terminal) dispatch({ type: 'stream/closed', id: sessionId, error: message(error) })
          return
        }
        throw error // surfaced by the composer, which keeps the user's input
      } finally {
        if (sessionId) streams.current.delete(sessionId)
      }
    },
    [notify],
  )

  const expandNode = useCallback(
    async (
      sessionId: string,
      nodeId: string,
      instructions: string | null,
      maxRefinements: number,
    ) => {
      const session = stateRef.current.sessions[sessionId]
      const node = findNode(session?.tree, nodeId)
      const label = (node?.parent_id === null ? node.title : node?.insight) ?? nodeId
      const short = label.length > 70 ? `${label.slice(0, 70)}…` : label
      dispatch({
        type: 'expand/start',
        sessionId,
        job: { nodeId, label: short, instructions, startedAt: new Date().toISOString() },
      })
      try {
        const response = await api.expandBranch({
          session_id: sessionId,
          node_id: nodeId,
          instructions,
          max_refinements: maxRefinements,
        })
        dispatch({ type: 'expand/done', sessionId, response, label: short })
        const added = response.expansion.added_node_ids.length
        if (response.status === 'completed') {
          notify({
            tone: 'success',
            title: `Branch deepened with ${added} new node${added === 1 ? '' : 's'}`,
            detail: short,
          })
        } else if (response.status === 'no_new_findings') {
          notify({
            tone: 'warning',
            title: 'No new findings',
            detail: 'The available evidence did not support additional nodes for this branch.',
          })
        } else if (response.status === 'duplicate') {
          notify({
            tone: 'info',
            title: 'Already expanded',
            detail: 'This branch was already expanded with the same instructions.',
          })
        }
      } catch (error) {
        dispatch({ type: 'expand/failed', sessionId, error: message(error), label: short })
        notify({ tone: 'danger', title: 'Branch expansion failed', detail: message(error) })
        // The backend restores the previous tree on failure; resync to be sure.
        void refreshSession(sessionId)
      }
    },
    [notify, refreshSession],
  )

  // Initial load. Readiness is checked on load and when the tab regains focus
  // (at most once a minute) instead of polling the backend continuously.
  useEffect(() => {
    void refreshList()
    let lastCheck = 0
    const check = async () => {
      if (Date.now() - lastCheck < 60000) return
      lastCheck = Date.now()
      dispatch({ type: 'backend', state: (await api.ready()) ? 'ready' : 'unavailable' })
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') void check()
    }
    void check()
    window.addEventListener('focus', onVisible)
    document.addEventListener('visibilitychange', onVisible)
    const active = streams.current
    return () => {
      window.removeEventListener('focus', onVisible)
      document.removeEventListener('visibilitychange', onVisible)
      active.forEach((controller) => controller.abort())
    }
  }, [refreshList])

  // Keep the selected session in the URL so reloads reopen it.
  useEffect(() => {
    const target = state.view === 'session' && state.selectedId ? `#/s/${state.selectedId}` : ''
    if (window.location.hash !== target) {
      history.replaceState(null, '', target || window.location.pathname + window.location.search)
    }
  }, [state.selectedId, state.view])

  // A hash-selected session that is not in the list still gets loaded.
  useEffect(() => {
    const id = state.selectedId
    if (
      id &&
      state.listStatus === 'ready' &&
      !state.sessions[id] &&
      !state.sessionLoad[id]
    ) {
      void refreshSession(id)
    }
  }, [state.selectedId, state.listStatus, state.sessions, state.sessionLoad, refreshSession])

  const stopResearch = useCallback(
    async (sessionId: string) => {
      try {
        const session = await api.cancelSession(sessionId)
        dispatch({ type: 'run/stopped', session })
        streams.current.get(sessionId)?.abort()
        notify({
          tone: 'info',
          title: 'Research stopped',
          detail: 'The backend stops at the next agent step.',
        })
      } catch (error) {
        notify({ tone: 'danger', title: 'Could not stop research', detail: message(error) })
        void refreshSession(sessionId) // it may already have finished
      }
    },
    [notify, refreshSession],
  )

  const renameSession = useCallback(
    async (sessionId: string, title: string) => {
      const previous = stateRef.current.sessions[sessionId]?.title ?? null
      dispatch({ type: 'session/title', id: sessionId, title })
      try {
        const saved = await api.renameSession(sessionId, title)
        dispatch({ type: 'session/title', id: sessionId, title: saved.title })
        return true
      } catch (error) {
        dispatch({ type: 'session/title', id: sessionId, title: previous })
        notify({ tone: 'danger', title: 'Could not rename session', detail: message(error) })
        return false
      }
    },
    [notify],
  )

  const deleteSession = useCallback(
    async (sessionId: string) => {
      try {
        await api.deleteSession(sessionId)
        streams.current.get(sessionId)?.abort()
        dispatch({ type: 'session/removed', id: sessionId })
        notify({ tone: 'success', title: 'Session deleted' })
        return true
      } catch (error) {
        notify({ tone: 'danger', title: 'Could not delete session', detail: message(error) })
        return false
      }
    },
    [notify],
  )

  const activityFor = useCallback(
    (session: ResearchSession) =>
      state.live[session.session_id]
        ? (state.activity[session.session_id] ?? [])
        : activityFromRecord(session),
    [state.live, state.activity],
  )

  const value = useMemo<WorkspaceApi>(
    () => ({
      state,
      selected: state.selectedId ? (state.sessions[state.selectedId] ?? null) : null,
      activityFor,
      refreshList,
      refreshSession,
      selectSession,
      openComposer: () => dispatch({ type: 'view', view: 'composer' }),
      closeComposer: () =>
        dispatch({ type: 'view', view: stateRef.current.selectedId ? 'session' : 'composer' }),
      startResearch,
      stopResearch,
      renameSession,
      deleteSession,
      selectNode: (sessionId, nodeId) => dispatch({ type: 'node/select', sessionId, nodeId }),
      expandNode,
      notify,
      dismissNotice: (id) => dispatch({ type: 'notice/dismiss', id }),
    }),
    [
      state,
      activityFor,
      refreshList,
      refreshSession,
      selectSession,
      startResearch,
      stopResearch,
      renameSession,
      deleteSession,
      expandNode,
      notify,
    ],
  )

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}

export function useWorkspace(): WorkspaceApi {
  const value = useContext(WorkspaceContext)
  if (!value) throw new Error('useWorkspace must be used inside WorkspaceProvider')
  return value
}
