import { describe, expect, it } from 'vitest'
import { activityFromEvent, appendActivity } from '../state/activity'

describe('activity mapping', () => {
  it('describes the initial snapshot without inventing counts', () => {
    const item = activityFromEvent({
      event_type: 'research_progress',
      data: { session_id: 's', source_count: 0, evidence_count: 0 },
    })
    expect(item.title).toBe('Researcher running')
    expect(item.detail).not.toMatch(/\d/)
  })

  it('reports critic decisions with the real iteration count', () => {
    const item = activityFromEvent({
      event_type: 'critic_progress',
      data: { session_id: 's', decision: 'revise', refinement_iterations: 1 },
    })
    expect(item).toMatchObject({ title: 'Critic requested refinement', tone: 'warning' })
  })

  it('collapses repeated identical progress snapshots', () => {
    const event = {
      event_type: 'research_progress' as const,
      data: { session_id: 's', source_count: 3, evidence_count: 9 },
    }
    const once = appendActivity([], activityFromEvent(event))
    expect(appendActivity(once, activityFromEvent(event))).toHaveLength(1)
  })
})
