import { describe, expect, it } from 'vitest'
import type { KnowledgeNode, ResearchSession } from '../api/types'
import { findNode, groundingFor, nodeKind, pathTo, treeStats } from '../lib/tree'

const node = (id: string, parent: string | null, children: KnowledgeNode[] = []): KnowledgeNode => ({
  node_id: id,
  parent_id: parent,
  title: id,
  insight: `Insight for ${id}`,
  children,
  source_ids: id === 'root' ? [] : ['s1'],
  citations:
    id === 'root' ? [] : [{ source_id: 's1', url: 'https://example.org/a', title: 'A', locator: null }],
  relevance_score: 0.9,
  confidence_score: 0.7,
})

const tree = {
  topic: 'topic',
  root: node('root', null, [
    node('node_f1', 'root', [node('node_fnd_x', 'node_f1')]),
    node('node_f2', 'root'),
  ]),
}

const session = {
  session_id: 's',
  tree,
  sources: [
    { source_id: 's1', url: 'https://example.org/a', title: 'A', retrieved_at: '', snippet: '', content: '', metadata: {} },
  ],
  evidence: [
    {
      evidence_id: 's1:chunk:0',
      source_id: 's1',
      source_url: 'https://example.org/a',
      source_title: 'A',
      chunk_index: 0,
      run_id: 's',
      branch_id: null,
      text: 'A passage long enough to be evidence.',
      locator: 'characters 0-37',
    },
  ],
  final_synthesis: [
    {
      finding_id: 'f1',
      claim: 'claim',
      evidence_ids: ['s1:chunk:0', 'missing'],
      source_ids: ['s1'],
      relevance_score: 1,
      confidence_score: 1,
    },
  ],
} as unknown as ResearchSession

describe('tree utilities', () => {
  it('classifies root, branch and leaf findings', () => {
    expect(nodeKind(tree.root)).toBe('root')
    expect(nodeKind(findNode(tree, 'node_f1')!)).toBe('branch')
    expect(nodeKind(findNode(tree, 'node_f2')!)).toBe('finding')
  })

  it('computes paths and stats', () => {
    expect(pathTo(tree, 'node_fnd_x').map((n) => n.node_id)).toEqual(['root', 'node_f1', 'node_fnd_x'])
    expect(pathTo(tree, 'nope')).toEqual([])
    expect(treeStats(tree)).toEqual({ nodes: 4, findings: 3, depth: 2 })
  })

  it('grounds a node only in evidence the session actually contains', () => {
    const grounding = groundingFor(session, findNode(tree, 'node_f1'))
    expect(grounding.finding?.finding_id).toBe('f1')
    expect(grounding.evidence.map((e) => e.evidence_id)).toEqual(['s1:chunk:0'])
    expect(grounding.sources.map((s) => s.source_id)).toEqual(['s1'])
  })

  it('returns no evidence when no finding backs the node', () => {
    const grounding = groundingFor(session, findNode(tree, 'node_f2'))
    expect(grounding.finding).toBeNull()
    expect(grounding.evidence).toEqual([])
  })
})
