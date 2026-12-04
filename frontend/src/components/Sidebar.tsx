import { LogOut, MoreHorizontal, Pencil, Plus, RefreshCw, Search, Square, Trash2, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ResearchSession, SessionStatus } from '../api/types'
import { signOut, useAuth } from '../auth/AuthContext'
import { ROUTES } from '../landing/routes'
import { relativeTime } from '../lib/format'
import { sessionTitle, statusLabel } from '../lib/status'
import { useWorkspace } from '../state/workspace'
import { BrandMark, Spinner } from './ui'

function AccountRow() {
  const { user } = useAuth()
  const [busy, setBusy] = useState(false)
  if (!user) return null
  const name = user.displayName || user.email || 'Signed in'
  return (
    <div className="sidebar-account">
      <span className="account-avatar" aria-hidden>
        {name.slice(0, 1).toUpperCase()}
      </span>
      <span className="account-name" title={user.email ?? undefined}>
        {name}
      </span>
      <button
        className="icon-btn icon-btn-sm"
        onClick={async () => {
          setBusy(true)
          try {
            await signOut()
            window.location.assign(ROUTES.home)
          } catch {
            setBusy(false)
          }
        }}
        disabled={busy}
        aria-label="Sign out"
        title="Sign out"
      >
        {busy ? <Spinner small /> : <LogOut size={14} />}
      </button>
    </div>
  )
}

type Mode = 'idle' | 'menu' | 'rename' | 'confirm-delete'

function SessionRow({
  session,
  status,
  active,
  onOpen,
}: {
  session: ResearchSession
  status: SessionStatus
  active: boolean
  onOpen: () => void
}) {
  const { renameSession, deleteSession, stopResearch } = useWorkspace()
  const [mode, setMode] = useState<Mode>('idle')
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const rowRef = useRef<HTMLLIElement>(null)
  const title = sessionTitle(session)
  const running = status === 'running' || status === 'created'

  // Close the menu on outside click or Escape.
  useEffect(() => {
    if (mode !== 'menu' && mode !== 'confirm-delete') return
    const onDown = (e: MouseEvent) => {
      if (!rowRef.current?.contains(e.target as Node)) setMode('idle')
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMode('idle')
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [mode])

  const saveRename = async () => {
    const next = draft.replace(/\s+/g, ' ').trim()
    if (!next || next === title) return setMode('idle')
    setBusy(true)
    await renameSession(session.session_id, next.slice(0, 200))
    setBusy(false)
    setMode('idle')
  }

  if (mode === 'rename') {
    return (
      <li ref={rowRef} className="session-row" data-active={active}>
        <form
          className="rename-form"
          onSubmit={(e) => {
            e.preventDefault()
            void saveRename()
          }}
        >
          <input
            className="input rename-input"
            autoFocus
            value={draft}
            maxLength={200}
            aria-label="Session name"
            disabled={busy}
            onFocus={(e) => e.currentTarget.select()}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => void saveRename()}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault()
                setMode('idle')
              }
            }}
          />
          <span className="field-hint">Enter to save · Esc to cancel</span>
        </form>
      </li>
    )
  }

  return (
    <li ref={rowRef} className="session-row" data-active={active} data-menu={mode !== 'idle'}>
      <button className="session-item" aria-current={active} onClick={onOpen}>
        <span className="session-topic" title={session.request.topic}>
          {title}
        </span>
        <span className="session-meta">
          <span className="state-dot" data-state={status} aria-hidden />
          <span>{statusLabel(status)}</span>
          <span aria-hidden>·</span>
          <span>{relativeTime(session.created_at)}</span>
        </span>
      </button>
      <button
        className="icon-btn icon-btn-sm row-menu-btn"
        aria-label={`Options for ${title}`}
        aria-haspopup="menu"
        aria-expanded={mode === 'menu'}
        onClick={() => setMode(mode === 'menu' ? 'idle' : 'menu')}
      >
        <MoreHorizontal size={15} />
      </button>

      {mode === 'menu' && (
        <div className="row-menu" role="menu" aria-label="Session options">
          <button
            role="menuitem"
            onClick={() => {
              setDraft(title)
              setMode('rename')
            }}
          >
            <Pencil size={13} /> Rename
          </button>
          {running && (
            <button
              role="menuitem"
              onClick={async () => {
                setMode('idle')
                await stopResearch(session.session_id)
              }}
            >
              <Square size={12} /> Stop research
            </button>
          )}
          <button role="menuitem" data-danger onClick={() => setMode('confirm-delete')}>
            <Trash2 size={13} /> Delete
          </button>
        </div>
      )}

      {mode === 'confirm-delete' && (
        <div className="row-menu row-confirm" role="alertdialog" aria-label="Confirm delete">
          <p>
            Delete this session{running ? ' and stop its run' : ''}? Its tree and evidence are
            removed permanently.
          </p>
          <div className="row-confirm-actions">
            <button className="btn btn-ghost btn-sm" onClick={() => setMode('idle')} disabled={busy}>
              Cancel
            </button>
            <button
              className="btn btn-danger btn-sm"
              autoFocus
              disabled={busy}
              onClick={async () => {
                setBusy(true)
                const ok = await deleteSession(session.session_id)
                setBusy(false)
                if (!ok) setMode('idle')
              }}
            >
              {busy ? <Spinner small /> : <Trash2 size={13} />} Delete
            </button>
          </div>
        </div>
      )}
    </li>
  )
}

export function Sidebar({ onNavigate, onClose }: { onNavigate: () => void; onClose: () => void }) {
  const { state, selectSession, openComposer, refreshList } = useWorkspace()
  const [query, setQuery] = useState('')

  const sessions = useMemo(() => {
    const q = query.trim().toLowerCase()
    return state.order
      .map((id) => state.sessions[id])
      .filter(Boolean)
      .filter(
        (s) =>
          !q ||
          s.request.topic.toLowerCase().includes(q) ||
          (s.title ?? '').toLowerCase().includes(q),
      )
  }, [state.order, state.sessions, query])

  const activeId = state.view === 'session' ? state.selectedId : null

  return (
    <aside className="panel sidebar" aria-label="Research sessions">
      <div className="sidebar-head">
        <div className="brand">
          <span className="brand-mark">
            <BrandMark />
          </span>
          <div>
            <div className="brand-name">Arbor</div>
            <div className="brand-tag">Research that grows with your questions.</div>
          </div>
        </div>
        <button className="icon-btn mobile-only" onClick={onClose} aria-label="Close sidebar">
          <X size={16} />
        </button>
      </div>

      <div className="sidebar-actions">
        <button
          className="btn btn-primary btn-block"
          onClick={() => {
            openComposer()
            onNavigate()
          }}
        >
          <Plus size={15} strokeWidth={2.4} />
          New research
        </button>
        <label className="search">
          <Search size={14} />
          <span className="sr-only">Filter sessions</span>
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter sessions"
            type="search"
          />
        </label>
      </div>

      <div className="group-label">
        <span>Sessions{state.listStatus === 'ready' ? ` · ${state.order.length}` : ''}</span>
        <button
          className="icon-btn icon-btn-sm"
          onClick={() => void refreshList()}
          aria-label="Refresh sessions"
          disabled={state.listStatus === 'loading'}
          title="Refresh sessions"
        >
          <RefreshCw size={13} className={state.listStatus === 'loading' ? 'spin' : undefined} />
        </button>
      </div>

      {state.listStatus === 'loading' && !state.order.length ? (
        <div className="list-note" aria-busy="true">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} style={{ display: 'grid', gap: 6, width: '100%' }}>
              <div className="skeleton" style={{ height: 12, width: `${80 - i * 9}%` }} />
              <div className="skeleton" style={{ height: 9, width: '40%' }} />
            </div>
          ))}
        </div>
      ) : state.listStatus === 'error' && !state.order.length ? (
        <div className="list-note" role="alert">
          <span>Could not load sessions. {state.listError}</span>
          <button className="btn btn-secondary btn-sm" onClick={() => void refreshList()}>
            Try again
          </button>
        </div>
      ) : !sessions.length ? (
        <div className="list-note">
          {query ? 'No sessions match this filter.' : 'No research yet. Start with a question.'}
        </div>
      ) : (
        <ul className="session-list">
          {sessions.map((session) => {
            const live = state.live[session.session_id]
            const status: SessionStatus = live?.phase === 'streaming' ? 'running' : session.status
            return (
              <SessionRow
                key={session.session_id}
                session={session}
                status={status}
                active={activeId === session.session_id}
                onOpen={() => {
                  selectSession(session.session_id)
                  onNavigate()
                }}
              />
            )
          })}
        </ul>
      )}

      <AccountRow />
      <div className="sidebar-foot">
        <span className="backend-state" title="GET /ready (MongoDB persistence)">
          <span
            className="state-dot"
            data-state={
              state.backend === 'ready'
                ? 'completed'
                : state.backend === 'unavailable'
                  ? 'failed'
                  : undefined
            }
            aria-hidden
          />
          {state.backend === 'ready'
            ? 'Backend ready'
            : state.backend === 'unavailable'
              ? 'Backend unavailable'
              : 'Checking backend…'}
        </span>
      </div>
    </aside>
  )
}
