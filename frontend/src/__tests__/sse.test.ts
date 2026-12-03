import { describe, expect, it } from 'vitest'
import { SseParser, parseFrame } from '../api/sse'

// Exactly what backend/app/api/routes/research.py::_sse() emits.
const frame = (type: string, data: object) =>
  `event: ${type}\ndata: ${JSON.stringify({ event_type: type, data })}\n\n`

describe('SseParser', () => {
  it('parses backend frames in order', () => {
    const parser = new SseParser()
    const events = parser.push(
      frame('session_started', { session_id: 's1' }) +
        frame('research_progress', { session_id: 's1', source_count: 2, evidence_count: 5 }),
    )
    expect(events.map((e) => e.event_type)).toEqual(['session_started', 'research_progress'])
    expect(events[1].data).toMatchObject({ source_count: 2, evidence_count: 5 })
  })

  it('buffers frames split across network chunks', () => {
    const parser = new SseParser()
    const text = frame('completed', { session_id: 's1', result_ref: '/api/research/s1' })
    expect(parser.push(text.slice(0, 17))).toEqual([])
    expect(parser.push(text.slice(17, 40))).toEqual([])
    const events = parser.push(text.slice(40))
    expect(events).toHaveLength(1)
    expect(events[0]).toMatchObject({ event_type: 'completed' })
  })

  it('handles CRLF line endings', () => {
    const parser = new SseParser()
    const text = frame('failed', { session_id: 's1', error: 'Research workflow failed' })
    expect(parser.push(text.replace(/\n/g, '\r\n'))[0]).toMatchObject({
      event_type: 'failed',
      data: { error: 'Research workflow failed' },
    })
  })

  it('ignores comments, unknown events and malformed JSON', () => {
    expect(parseFrame(': keep-alive')).toBeNull()
    expect(parseFrame('event: mystery\ndata: {"event_type":"mystery","data":{}}')).toBeNull()
    expect(parseFrame('event: completed\ndata: {not json')).toBeNull()
  })
})
