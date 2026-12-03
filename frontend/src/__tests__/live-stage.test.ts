import { describe, expect, it } from 'vitest'
import type { StreamEvent } from '../api/types'
import { liveStageAfter, type LiveStage } from '../state/activity'

const s = 's'

describe('live pipeline stage', () => {
  it('follows a refinement pass back through Researcher and Synthesizer', () => {
    const events: StreamEvent[] = [
      { event_type: 'session_started', data: { session_id: s } },
      { event_type: 'research_activity', data: { session_id: s, stage: 'search', total: 3 } },
      { event_type: 'research_progress', data: { session_id: s, source_count: 3, evidence_count: 12 } },
      { event_type: 'synthesis_progress', data: { session_id: s, finding_count: 0 } },
      {
        event_type: 'critic_progress',
        data: { session_id: s, decision: 'revise', refinement_iterations: 0, will_refine: true },
      },
      { event_type: 'research_activity', data: { session_id: s, stage: 'cache', reused: 4, total: 8 } },
      { event_type: 'research_progress', data: { session_id: s, source_count: 5, evidence_count: 16 } },
      { event_type: 'synthesis_progress', data: { session_id: s, finding_count: 4 } },
      {
        event_type: 'critic_progress',
        data: { session_id: s, decision: 'revise', refinement_iterations: 1, will_refine: false },
      },
    ]
    const seen: LiveStage[] = []
    let stage: LiveStage = 'research'
    for (const event of events) {
      stage = liveStageAfter(stage, event)
      seen.push(stage)
    }
    expect(seen).toEqual([
      'research', // session started: Researcher running
      'research', // in-node search progress
      'synthesis', // Researcher finished -> Synthesizer running (the slow step)
      'critic',
      'research', // Critic asked for refinement
      'research',
      'synthesis', // pass 2 synthesis, not Critic
      'critic',
      'organizer', // no more passes
    ])
  })
})
