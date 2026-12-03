import type { StreamEvent, StreamEventType } from './types'

const KNOWN: ReadonlySet<StreamEventType> = new Set([
  'session_started',
  'research_progress',
  'synthesis_progress',
  'critic_progress',
  'tree_update',
  'completed',
  'failed',
  'cancelled',
  'research_activity',
])

/**
 * Incremental parser for `text/event-stream` bodies. Feed it decoded text
 * chunks as they arrive; it returns every complete event in order and keeps
 * any partial frame buffered for the next chunk.
 */
export class SseParser {
  private buffer = ''

  push(chunk: string): StreamEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, '\n')
    const events: StreamEvent[] = []
    let boundary = this.buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const frame = this.buffer.slice(0, boundary)
      this.buffer = this.buffer.slice(boundary + 2)
      const event = parseFrame(frame)
      if (event) events.push(event)
      boundary = this.buffer.indexOf('\n\n')
    }
    return events
  }
}

export function parseFrame(frame: string): StreamEvent | null {
  let name: string | null = null
  const data: string[] = []
  for (const line of frame.split('\n')) {
    if (!line || line.startsWith(':')) continue
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') name = value
    else if (field === 'data') data.push(value)
  }
  if (!data.length) return null
  let payload: unknown
  try {
    payload = JSON.parse(data.join('\n'))
  } catch {
    return null
  }
  if (!payload || typeof payload !== 'object') return null
  const record = payload as { event_type?: unknown; data?: unknown }
  const type = (record.event_type ?? name) as StreamEventType
  if (!KNOWN.has(type) || !record.data || typeof record.data !== 'object') {
    return null
  }
  return { event_type: type, data: record.data } as StreamEvent
}
