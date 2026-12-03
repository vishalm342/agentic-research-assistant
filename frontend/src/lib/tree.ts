import type {
  EvidenceChunk,
  KnowledgeNode,
  KnowledgeTree,
  ResearchFinding,
  ResearchSession,
  SourceRecord,
} from '../api/types'

export type NodeKind = 'root' | 'branch' | 'finding'

export function nodeKind(node: KnowledgeNode): NodeKind {
  if (node.parent_id === null) return 'root'
  return node.children.length ? 'branch' : 'finding'
}

export function* walk(node: KnowledgeNode): Generator<KnowledgeNode> {
  yield node
  for (const child of node.children) yield* walk(child)
}

export function findNode(
  tree: KnowledgeTree | null | undefined,
  nodeId: string | null | undefined,
): KnowledgeNode | null {
  if (!tree || !nodeId) return null
  for (const node of walk(tree.root)) if (node.node_id === nodeId) return node
  return null
}

/** Root → node path (inclusive), or [] when the node is not in the tree. */
export function pathTo(tree: KnowledgeTree, nodeId: string): KnowledgeNode[] {
  const visit = (node: KnowledgeNode, trail: KnowledgeNode[]): KnowledgeNode[] => {
    const next = [...trail, node]
    if (node.node_id === nodeId) return next
    for (const child of node.children) {
      const found = visit(child, next)
      if (found.length) return found
    }
    return []
  }
  return visit(tree.root, [])
}

export function treeStats(tree: KnowledgeTree | null | undefined) {
  if (!tree) return { nodes: 0, findings: 0, depth: 0 }
  let nodes = 0
  let findings = 0
  let depth = 0
  const visit = (node: KnowledgeNode, level: number) => {
    nodes += 1
    if (node.parent_id !== null) findings += 1
    depth = Math.max(depth, level)
    node.children.forEach((child) => visit(child, level + 1))
  }
  visit(tree.root, 0)
  return { nodes, findings, depth }
}

/** Unique source ids cited by a node (deduplicated, order preserved). */
export function nodeSourceIds(node: KnowledgeNode): string[] {
  return [
    ...new Set([...node.source_ids, ...node.citations.map((c) => c.source_id)]),
  ]
}

export interface Grounding {
  finding: ResearchFinding | null
  evidence: EvidenceChunk[]
  sources: SourceRecord[]
}

/**
 * Resolve the exact evidence behind a node using backend data only:
 * node_id `node_<finding_id>` → finding → evidence_ids → session evidence.
 * Returns empty lists when the session does not contain the records.
 */
export function groundingFor(
  session: ResearchSession | null | undefined,
  node: KnowledgeNode | null,
): Grounding {
  if (!session || !node) return { finding: null, evidence: [], sources: [] }
  const finding =
    session.final_synthesis.find((f) => `node_${f.finding_id}` === node.node_id) ??
    null
  const evidenceById = new Map(session.evidence.map((e) => [e.evidence_id, e]))
  const evidence = (finding?.evidence_ids ?? [])
    .map((id) => evidenceById.get(id))
    .filter((e): e is EvidenceChunk => Boolean(e))
  const sourceById = new Map(session.sources.map((s) => [s.source_id, s]))
  const sources = nodeSourceIds(node)
    .map((id) => sourceById.get(id))
    .filter((s): s is SourceRecord => Boolean(s))
  return { finding, evidence, sources }
}

export function hostname(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}
