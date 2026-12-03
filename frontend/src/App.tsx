import { AlertTriangle, CheckCircle2, Info, Menu, X, XCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Composer } from './components/Composer'
import { Inspector } from './components/Inspector'
import { SessionView, type TreeMode } from './components/SessionView'
import { Sidebar } from './components/Sidebar'
import { BrandMark } from './components/ui'
import { useWorkspace, WorkspaceProvider } from './state/workspace'

const wide = () => window.matchMedia('(min-width: 1280px)').matches
const narrow = () => window.matchMedia('(max-width: 699px)').matches

function Notices() {
  const { state, dismissNotice } = useWorkspace()
  const icon = {
    success: <CheckCircle2 size={16} />,
    warning: <AlertTriangle size={16} />,
    danger: <XCircle size={16} />,
    info: <Info size={16} />,
  }
  return (
    <div className="toasts" aria-live="polite">
      {state.notices.map((notice) => (
        <div className="toast" key={notice.id} data-tone={notice.tone} role="status">
          {icon[notice.tone]}
          <div>
            <div className="toast-title">{notice.title}</div>
            {notice.detail && <div className="toast-detail">{notice.detail}</div>}
          </div>
          <button className="icon-btn icon-btn-sm" onClick={() => dismissNotice(notice.id)} aria-label="Dismiss">
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  )
}

function Workspace() {
  const { state, selected } = useWorkspace()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [inspectorOpen, setInspectorOpen] = useState(wide)
  const [inspectorTab, setInspectorTab] = useState<'evidence' | 'activity'>('evidence')
  const [mode, setMode] = useState<TreeMode>(() => (narrow() ? 'outline' : 'map'))
  const [composerSeed, setComposerSeed] = useState<{ topic: string; key: number } | null>(null)
  const { openComposer } = useWorkspace()

  const sessionId = state.selectedId
  const nodeId = sessionId ? state.selectedNode[sessionId] : null
  const live = sessionId ? state.live[sessionId] : undefined
  const streaming = live?.phase === 'streaming'

  // Selecting a node brings its evidence into view; while a run streams the
  // activity feed is the most useful tab. (State adjusted during render.)
  const [seenNode, setSeenNode] = useState(nodeId)
  if (nodeId !== seenNode) {
    setSeenNode(nodeId)
    if (nodeId) {
      setInspectorTab('evidence')
      setInspectorOpen(true)
    }
  }
  const streamKey = streaming ? sessionId : null
  const [seenStream, setSeenStream] = useState(streamKey)
  if (streamKey !== seenStream) {
    setSeenStream(streamKey)
    if (streamKey) setInspectorTab('activity')
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setSidebarOpen(false)
        if (!wide()) setInspectorOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const showSession = state.view === 'session' && Boolean(sessionId)

  return (
    <div
      className="app"
      data-sidebar={sidebarOpen ? 'open' : 'closed'}
      data-inspector={showSession && inspectorOpen ? 'open' : 'closed'}
    >
      <Sidebar onNavigate={() => setSidebarOpen(false)} onClose={() => setSidebarOpen(false)} />

      {showSession ? (
        <SessionView
          mode={mode}
          onMode={setMode}
          onOpenSidebar={() => setSidebarOpen(true)}
          onToggleInspector={() => setInspectorOpen((v) => !v)}
          inspectorOpen={inspectorOpen}
          onRetry={(topic) => {
            setComposerSeed({ topic, key: Date.now() })
            openComposer()
          }}
        />
      ) : (
        <main className="panel main">
          <header className="main-head mobile-only" style={{ display: 'flex' }}>
            <button className="icon-btn" onClick={() => setSidebarOpen(true)} aria-label="Open sessions">
              <Menu size={17} />
            </button>
            <span className="brand">
              <span className="brand-mark">
                <BrandMark />
              </span>
              <span className="brand-name">Arbor</span>
            </span>
          </header>
          <Composer key={composerSeed?.key ?? 'new'} initialTopic={composerSeed?.topic} />
        </main>
      )}

      {showSession && (
        <Inspector
          session={selected}
          live={live}
          tab={inspectorTab}
          onTab={setInspectorTab}
          onClose={() => setInspectorOpen(false)}
        />
      )}

      <div className="scrim scrim-sidebar" onClick={() => setSidebarOpen(false)} aria-hidden />
      {showSession && (
        <div className="scrim scrim-inspector" onClick={() => setInspectorOpen(false)} aria-hidden />
      )}
      <Notices />
    </div>
  )
}

export default function App() {
  return (
    <WorkspaceProvider>
      <Workspace />
    </WorkspaceProvider>
  )
}
