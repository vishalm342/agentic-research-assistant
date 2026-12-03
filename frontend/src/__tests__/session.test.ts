import { describe, expect, it } from 'vitest'
import { SseParser } from '../api/sse'
import { sessionTitle, statusLabel } from '../lib/status'
import { activityFromEvent } from '../state/activity'

describe('stop / rename support', () => {
  it('parses the backend cancelled event', () => {
    const parser = new SseParser()
    const [event] = parser.push(
      'event: cancelled\ndata: {"event_type":"cancelled","data":{"session_id":"s1"}}\n\n',
    )
    expect(event).toEqual({ event_type: 'cancelled', data: { session_id: 's1' } })
    expect(activityFromEvent(event)).toMatchObject({ title: 'Research stopped', tone: 'warning' })
  })

  it('shows the renamed title but falls back to the topic', () => {
    expect(sessionTitle({ title: 'My run', request: { topic: 'topic' } })).toBe('My run')
    expect(sessionTitle({ title: '  ', request: { topic: 'topic' } })).toBe('topic')
    expect(sessionTitle({ title: null, request: { topic: 'topic' } })).toBe('topic')
    expect(statusLabel('cancelled')).toBe('Stopped')
  })
})

describe('in-node research progress', () => {
  it('updates one row in place as embedding batches finish', async () => {
    const { appendActivity } = await import('../state/activity')
    const embed = (done: number) =>
      activityFromEvent({
        event_type: 'research_activity',
        data: { session_id: 's', stage: 'embed', done, total: 90 },
      })
    let list = appendActivity([], embed(8))
    list = appendActivity(list, embed(16))
    expect(list).toHaveLength(1)
    expect(list[0].detail).toBe('16/90 passages embedded')
    list = appendActivity(list, embed(90))
    expect(list[0].title).toBe('Evidence indexed')
  })
})

describe('embedding cache event', () => {
  it('reports reused embeddings from the backend', () => {
    const item = activityFromEvent({
      event_type: 'research_activity',
      data: { session_id: 's', stage: 'cache', reused: 45, total: 50 },
    })
    expect(item).toMatchObject({ title: 'Reused cached embeddings', key: 'cache' })
    expect(item.detail).toBe('45/50 passages were already embedded')
  })
})
