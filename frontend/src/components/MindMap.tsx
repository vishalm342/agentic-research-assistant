import { Maximize2, Minus, Plus } from 'lucide-react'
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from 'react'
import type { KnowledgeNode, KnowledgeTree } from '../api/types'
import { hostname, nodeKind, pathTo, treeStats } from '../lib/tree'
import { plural } from '../lib/format'
import { ConfidenceMini, Spinner } from './ui'

export interface TreeViewProps {
  tree: KnowledgeTree
  sourceCount: number
  selectedId: string | null
  onSelect: (nodeId: string) => void
  collapsed: Set<string>
  onToggle: (nodeId: string) => void
  freshIds: Set<string>
  workingId: string | null
}

interface Link {
  key: string
  d: string
  active: boolean
}

const MIN_ZOOM = 0.25
const MAX_ZOOM = 1.75

export function CitationChips({ node, max = 2 }: { node: KnowledgeNode; max?: number }) {
  const seen = new Set<string>()
  const unique = node.citations.filter((c) => {
    if (seen.has(c.url)) return false
    seen.add(c.url)
    return true
  })
  const shown = unique.slice(0, max)
  return (
    <>
      {shown.map((citation) => (
        <a
          key={citation.url}
          className="chip chip-cite"
          href={citation.url}
          target="_blank"
          rel="noopener noreferrer"
          title={`${citation.title} — opens source`}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
        >
          {hostname(citation.url)}
        </a>
      ))}
      {unique.length > max && (
        <span className="chip" title={`${unique.length} cited sources`}>
          +{unique.length - max}
        </span>
      )}
    </>
  )
}

function MapNode({
  node,
  tree,
  sourceCount,
  props,
}: {
  node: KnowledgeNode
  tree: KnowledgeTree
  sourceCount: number
  props: TreeViewProps
}) {
  const kind = nodeKind(node)
  const selected = props.selectedId === node.node_id
  const fresh = props.freshIds.has(node.node_id)
  const working = props.workingId === node.node_id
  const isCollapsed = props.collapsed.has(node.node_id)
  const select = () => props.onSelect(node.node_id)
  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      select()
    }
  }

  let card
  if (kind === 'root') {
    const stats = treeStats(tree)
    card = (
      <button className="mm-node mm-root" aria-pressed={selected} onClick={select}>
        <span className="mm-text">{tree.topic}</span>
        <span className="mm-meta">
          <span>{plural(stats.findings, 'finding')}</span>
          <span aria-hidden="true">·</span>
          <span>{plural(sourceCount, 'source')}</span>
        </span>
      </button>
    )
  } else {
    card = (
      <div
        role="button"
        tabIndex={0}
        aria-pressed={selected}
        className={`mm-node ${kind === 'branch' ? 'mm-parent' : 'mm-finding'}`}
        data-fresh={fresh}
        onClick={select}
        onKeyDown={onKey}
        aria-label={`${kind === 'branch' ? 'Branch' : 'Finding'}: ${node.insight}`}
      >
        <p className="mm-text">{node.insight}</p>
        <div className="mm-foot">
          {fresh && <span className="chip chip-new">New</span>}
          {working && (
            <span className="mm-working">
              <Spinner small /> Researching
            </span>
          )}
          <CitationChips node={node} />
          <ConfidenceMini value={node.confidence_score} />
        </div>
      </div>
    )
  }

  return (
    <div className="mm-branch">
      <div className="mm-anchor" data-node={node.node_id}>
        {card}
        {node.children.length > 0 && (
          <button
            className="mm-toggle"
            onClick={() => props.onToggle(node.node_id)}
            aria-expanded={!isCollapsed}
            aria-label={`${isCollapsed ? 'Expand' : 'Collapse'} ${plural(node.children.length, 'child', 'children')}`}
            title={isCollapsed ? `Show ${node.children.length}` : 'Collapse'}
          >
            {isCollapsed ? `+${node.children.length}` : '−'}
          </button>
        )}
      </div>
      {node.children.length > 0 && !isCollapsed && (
        <div className="mm-children">
          {node.children.map((child) => (
            <MapNode
              key={child.node_id}
              node={child}
              tree={tree}
              sourceCount={sourceCount}
              props={props}
            />
          ))}
        </div>
      )}
    </div>
  )
}

export function MindMap(props: TreeViewProps) {
  const { tree, collapsed, selectedId } = props
  const viewportRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const [view, setView] = useState({ x: 0, y: 0, k: 1 })
  const viewRef = useRef(view)
  useLayoutEffect(() => {
    viewRef.current = view
  })
  const [links, setLinks] = useState<Link[]>([])
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [dragging, setDragging] = useState(false)
  const drag = useRef<{ x: number; y: number; vx: number; vy: number } | null>(null)
  const fittedFor = useRef<string | null>(null)

  const measure = useCallback(() => {
    const stage = stageRef.current
    if (!stage) return
    const k = viewRef.current.k
    const stageRect = stage.getBoundingClientRect()
    const anchors = new Map<string, DOMRect>()
    stage.querySelectorAll<HTMLElement>('[data-node]').forEach((el) => {
      anchors.set(el.dataset.node!, el.getBoundingClientRect())
    })
    const activePath = new Set(selectedId ? pathTo(tree, selectedId).map((n) => n.node_id) : [])
    const next: Link[] = []
    const visit = (node: KnowledgeNode) => {
      if (collapsed.has(node.node_id)) return
      const from = anchors.get(node.node_id)
      for (const child of node.children) {
        const to = anchors.get(child.node_id)
        if (from && to) {
          const x1 = (from.right - stageRect.left) / k
          const y1 = (from.top + from.height / 2 - stageRect.top) / k
          const x2 = (to.left - stageRect.left) / k
          const y2 = (to.top + to.height / 2 - stageRect.top) / k
          const dx = Math.max(24, (x2 - x1) * 0.55)
          next.push({
            key: `${node.node_id}>${child.node_id}`,
            d: `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`,
            active: activePath.has(child.node_id) && activePath.has(node.node_id),
          })
        }
        visit(child)
      }
    }
    visit(tree.root)
    setLinks(next)
    setSize({ w: stage.offsetWidth, h: stage.offsetHeight })
  }, [tree, collapsed, selectedId])

  const fit = useCallback(() => {
    const viewport = viewportRef.current
    const stage = stageRef.current
    if (!viewport || !stage) return
    const vw = viewport.clientWidth
    const vh = viewport.clientHeight
    const w = stage.offsetWidth
    const h = stage.offsetHeight
    if (!w || !h) return
    const k = Math.min(1, Math.max(MIN_ZOOM, Math.min((vw - 24) / w, (vh - 64) / h)))
    setView({ k, x: Math.max(0, (vw - w * k) / 2), y: Math.max(0, (vh - 40 - h * k) / 2) })
  }, [])

  useLayoutEffect(() => {
    measure()
  }, [measure])

  // Re-measure when node text reflows (fonts, resize, new children).
  useEffect(() => {
    const stage = stageRef.current
    if (!stage) return
    const observer = new ResizeObserver(() => measure())
    observer.observe(stage)
    void document.fonts?.ready.then(() => measure())
    return () => observer.disconnect()
  }, [measure])

  // Fit once per tree topic/root (new session); later updates keep the view.
  useLayoutEffect(() => {
    const key = `${tree.topic}|${tree.root.node_id}`
    if (fittedFor.current !== key) {
      fittedFor.current = key
      fit()
    }
  }, [tree, fit])

  const zoomAt = useCallback((factor: number, cx?: number, cy?: number) => {
    const viewport = viewportRef.current
    if (!viewport) return
    setView((v) => {
      const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, v.k * factor))
      const px = cx ?? viewport.clientWidth / 2
      const py = cy ?? viewport.clientHeight / 2
      return { k, x: px - ((px - v.x) * k) / v.k, y: py - ((py - v.y) * k) / v.k }
    })
  }, [])

  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      if (e.ctrlKey || e.metaKey) {
        const rect = viewport.getBoundingClientRect()
        zoomAt(Math.exp(-e.deltaY * 0.0022), e.clientX - rect.left, e.clientY - rect.top)
      } else {
        setView((v) => ({ ...v, x: v.x - e.deltaX, y: v.y - e.deltaY }))
      }
    }
    viewport.addEventListener('wheel', onWheel, { passive: false })
    return () => viewport.removeEventListener('wheel', onWheel)
  }, [zoomAt])

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return
    if ((e.target as HTMLElement).closest('.mm-node, .mm-toggle, a, button')) return
    drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y }
    e.currentTarget.setPointerCapture(e.pointerId)
    setDragging(true)
  }
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const start = drag.current
    if (!start) return
    setView((v) => ({ ...v, x: start.vx + e.clientX - start.x, y: start.vy + e.clientY - start.y }))
  }
  const endDrag = () => {
    drag.current = null
    setDragging(false)
  }

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.target !== e.currentTarget) return
    if (e.key === '+' || e.key === '=') zoomAt(1.2)
    else if (e.key === '-') zoomAt(1 / 1.2)
    else if (e.key === '0') fit()
    else return
    e.preventDefault()
  }

  return (
    <div
      ref={viewportRef}
      className="map-viewport"
      data-dragging={dragging}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onKeyDown={onKeyDown}
      tabIndex={0}
      aria-label="Knowledge tree map. Drag to pan, Ctrl + scroll to zoom, 0 to fit."
    >
      <div
        ref={stageRef}
        className="map-stage"
        style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}
      >
        <svg className="map-links" width={size.w} height={size.h} aria-hidden>
          {links.map((link) => (
            <path key={link.key} d={link.d} data-active={link.active} />
          ))}
        </svg>
        <MapNode node={tree.root} tree={tree} sourceCount={props.sourceCount} props={props} />
      </div>

      <div className="map-controls" role="toolbar" aria-label="Zoom">
        <button className="icon-btn icon-btn-sm" onClick={() => zoomAt(1 / 1.2)} aria-label="Zoom out">
          <Minus size={14} />
        </button>
        <span className="zoom-value" aria-live="polite">
          {Math.round(view.k * 100)}%
        </span>
        <button className="icon-btn icon-btn-sm" onClick={() => zoomAt(1.2)} aria-label="Zoom in">
          <Plus size={14} />
        </button>
        <span className="divider" aria-hidden />
        <button className="icon-btn icon-btn-sm" onClick={fit} aria-label="Fit to view" title="Fit (0)">
          <Maximize2 size={13} />
        </button>
      </div>
      <div className="map-hint" aria-hidden>
        <kbd>Ctrl</kbd>+ scroll to zoom · drag to pan
      </div>
    </div>
  )
}
