import type { SessionStatus } from '../api/types'

export const STATUS: Record<SessionStatus, { label: string; tone: string }> = {
  created: { label: 'Queued', tone: 'live' },
  running: { label: 'Researching', tone: 'live' },
  expanding: { label: 'Deepening branch', tone: 'live' },
  completed: { label: 'Completed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  cancelled: { label: 'Stopped', tone: 'warning' },
}

export function sessionTitle(session: { title: string | null; request: { topic: string } }) {
  return session.title?.trim() || session.request.topic
}

export function statusLabel(status: SessionStatus) {
  return STATUS[status]?.label ?? status
}
