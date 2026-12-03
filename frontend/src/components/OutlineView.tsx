import { ChevronRight } from 'lucide-react'
import { useRef, type KeyboardEvent } from 'react'
import type { KnowledgeNode } from '../api/types'
import { plural } from '../lib/format'
import { nodeKind, treeStats } from '../lib/tree'
import { CitationChips, type TreeViewProps } from './MindMap'
import { ConfidenceMini, Spinner } from './ui'

export function OutlineView(props: TreeViewProps) {
  const { tree } = props
  const rootRef = useRef<HTMLDivElement>(null)

  // Roving focus over visible rows (WAI-ARIA tree pattern, simplified).
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const rows = Array.from(
      rootRef.current?.querySelectorAll<HTMLElement>('[role="treeitem"] > .ol-row') ?? [],
    )
    const index = rows.indexOf(document.activeElement as HTMLElement)
    if (index === -1) return
    const row = rows[index]
    const item = row.parentElement!
    const id = item.dataset.node!
    const expandable = item.getAttribute('aria-expanded') !== null
    const open = item.getAttribute('aria-expanded') === 'true'
    switch (e.key) {
      case 'ArrowDown':
        rows[index + 1]?.focus()
        break
      case 'ArrowUp':
        rows[index - 1]?.focus()
        break
      case 'ArrowRight':
        if (expandable && !open) props.onToggle(id)
        else rows[index + 1]?.focus()
        break
      case 'ArrowLeft':
        if (expandable && open) props.onToggle(id)
        else
          item.parentElement
            ?.closest<HTMLElement>('[role="treeitem"]')
            ?.querySelector<HTMLElement>(':scope > .ol-row')
            ?.focus()
        break
      case 'Enter':
      case ' ':
        props.onSelect(id)
        break
      default:
        return
    }
    e.preventDefault()
  }

  const renderNode = (node: KnowledgeNode, level: number) => {
    const kind = nodeKind(node)
    const hasChildren = node.children.length > 0
    const open = hasChildren && !props.collapsed.has(node.node_id)
    const selected = props.selectedId === node.node_id
    const stats = kind === 'root' ? treeStats(tree) : null
    return (
      <li
        key={node.node_id}
        role="treeitem"
        data-node={node.node_id}
        aria-level={level}
        aria-selected={selected}
        aria-expanded={hasChildren ? open : undefined}
        className={kind === 'root' ? 'ol-root' : undefined}
      >
        <div
          className="ol-row"
          tabIndex={selected || (!props.selectedId && kind === 'root') ? 0 : -1}
          aria-selected={selected}
          onClick={() => props.onSelect(node.node_id)}
        >
          {hasChildren ? (
            <button
              className="ol-caret"
              data-open={open}
              tabIndex={-1}
              aria-label={open ? 'Collapse' : 'Expand'}
              onClick={(e) => {
                e.stopPropagation()
                props.onToggle(node.node_id)
              }}
            >
              <ChevronRight size={14} />
            </button>
          ) : (
            <span className="ol-leaf-dot" aria-hidden />
          )}
          <div className="ol-body">
            <span className="ol-text">{kind === 'root' ? tree.topic : node.insight}</span>
            <span className="ol-meta">
              {stats ? (
                <span className="muted" style={{ fontSize: 11.5 }}>
                  {plural(stats.findings, 'finding')} · {plural(props.sourceCount, 'source')}
                </span>
              ) : (
                <>
                  {props.freshIds.has(node.node_id) && <span className="chip chip-new">New</span>}
                  {props.workingId === node.node_id && (
                    <span className="mm-working">
                      <Spinner small /> Researching
                    </span>
                  )}
                  {hasChildren && <span className="chip">{plural(node.children.length, 'sub-finding')}</span>}
                  <CitationChips node={node} max={3} />
                  <ConfidenceMini value={node.confidence_score} />
                </>
              )}
            </span>
          </div>
        </div>
        {open && <ul role="group">{node.children.map((child) => renderNode(child, level + 1))}</ul>}
      </li>
    )
  }

  return (
    <div className="outline" ref={rootRef} onKeyDown={onKeyDown}>
      <ul role="tree" aria-label={`Knowledge tree: ${tree.topic}`}>
        {renderNode(tree.root, 1)}
      </ul>
    </div>
  )
}
