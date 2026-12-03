import type {
  BranchExpansionResponse,
  ResearchSession,
  StreamEvent,
} from '../api/types'
import { plural, toDate } from '../lib/format'
import { treeStats } from '../lib/tree'

/** The graph node currently running in a live run. */
export type LiveStage = 'research' | 'synthesis' | 'critic' | 'organizer'

/**
 * Advance the running stage from one stream event. The backend graph always
 * runs researcher -> synthesizer -> critic -> (researcher | organizer), and a
 * *_progress event is sent only when its node has finished, so the next node
 * is the one now running. Other events leave the stage unchanged.
 */
export function liveStageAfter(current: LiveStage, event: StreamEvent): LiveStage {
  switch (event.event_type) {
    case 'research_activity':
      return 'research'
    case 'research_progress':
      return 'synthesis'
    case 'synthesis_progress':
      return 'critic'
    case 'critic_progress':
      return event.data.will_refine ? 'research' : 'organizer'
    case 'tree_update':
      return 'organizer'
    default:
      return current
  }
}

export type ActivityKind =
  | 'request'
  | 'session'
  | 'research'
  | 'synthesis'
  | 'critic'
  | 'tree'
  | 'completed'
  | 'failed'
  | 'expand'
  | 'expand-result'
  | 'warning'

export interface ActivityEntry {
  id: string
  kind: ActivityKind
  at: string // ISO timestamp (client receive time for live events)
  title: string
  detail?: string
  tone?: 'default' | 'success' | 'warning' | 'danger'
  /** live = observed SSE event; record = reconstructed from stored session fields */
  origin: 'live' | 'record'
  /** Entries sharing a key update in place (e.g. embedding 8/90 → 16/90). */
  key?: string
}

let counter = 0
const nextId = () => `a${Date.now().toString(36)}${(counter++).toString(36)}`

export function entry(
  kind: ActivityKind,
  title: string,
  extra: Partial<Omit<ActivityEntry, 'id' | 'kind' | 'title'>> = {},
): ActivityEntry {
  return {
    id: nextId(),
    kind,
    title,
    at: extra.at ?? new Date().toISOString(),
    origin: extra.origin ?? 'live',
    key: extra.key,
    detail: extra.detail,
    tone: extra.tone ?? 'default',
  }
}

/** Translate one backend SSE event into a timeline entry (no invented data). */
export function activityFromEvent(event: StreamEvent): ActivityEntry {
  switch (event.event_type) {
    case 'session_started':
      return entry('session', 'Session started', {
        detail: `Session ${event.data.session_id.slice(0, 8)} persisted`,
      })
    case 'research_progress': {
      const { source_count, evidence_count } = event.data
      if (!source_count && !evidence_count) {
        return entry('research', 'Researcher running', {
          detail: 'Searching and reading sources',
        })
      }
      return entry('research', 'Sources retrieved', {
        detail: `${plural(source_count, 'source')} · ${plural(
          evidence_count,
          'evidence passage',
        )}`,
      })
    }
    case 'synthesis_progress':
      return entry('synthesis', 'Findings synthesized', {
        detail: plural(event.data.finding_count, 'grounded finding'),
      })
    case 'critic_progress':
      return event.data.decision === 'accept'
        ? entry('critic', 'Critic accepted findings', {
            detail: `After ${plural(event.data.refinement_iterations, 'refinement')}`,
            tone: 'success',
          })
        : entry('critic', 'Critic requested refinement', {
            detail: event.data.will_refine
              ? `Additional research requested: ${(event.data.focus ?? []).join('; ') || 'address coverage and support concerns'}`
              : `No additional passes configured; ${event.data.focus?.join('; ') || 'current findings retained'}`,
            tone: 'warning',
          })
    case 'tree_update': {
      const stats = treeStats(event.data.tree)
      return entry('tree', 'Knowledge tree updated', {
        detail: `${plural(stats.findings, 'finding')} under “${event.data.tree.topic}”`,
      })
    }
    case 'completed':
      return entry('completed', 'Research completed', { tone: 'success' })
    case 'failed':
      return entry('failed', 'Research failed', {
        detail: event.data.error,
        tone: 'danger',
      })
    case 'research_activity': {
      const data = event.data
      if (data.stage === 'search') {
        return entry('research', 'Search complete', {
          detail: `${plural(data.total, 'candidate source')} found`,
          key: 'search',
        })
      }
      if (data.stage === 'fetch') {
        return entry('research', 'Reading sources', {
          detail: `${data.done}/${data.total} pages processed · ${plural(data.passages, 'passage')}`,
          key: 'fetch',
        })
      }
      if (data.stage === 'cache') {
        return entry('research', 'Reused cached embeddings', {
          detail: `${data.reused}/${data.total} passages were already embedded`,
          key: 'cache',
        })
      }
      return entry('research', data.done < data.total ? 'Embedding evidence' : 'Evidence indexed', {
        detail: `${data.done}/${data.total} passages embedded`,
        key: 'embed',
      })
    }
    case 'cancelled':
      return entry('failed', 'Research stopped', {
        detail: 'Stopped at the next agent step; nothing was saved for this run.',
        tone: 'warning',
      })
  }
}

/** Collapse repeated identical progress rows (the stream re-emits snapshots). */
export function appendActivity(
  list: ActivityEntry[],
  next: ActivityEntry,
): ActivityEntry[] {
  const last = list[list.length - 1]
  if (last && last.kind === next.kind && last.title === next.title && last.detail === next.detail) {
    return list
  }
  if (next.key) {
    const index = list.findIndex((item) => item.key === next.key)
    if (index !== -1) {
      // Update the progress row in place, keeping its original timestamp.
      const copy = [...list]
      copy[index] = { ...next, id: list[index].id, at: list[index].at }
      return copy
    }
  }
  return [...list, next]
}

export function expansionActivity(
  response: BranchExpansionResponse,
  nodeLabel: string,
): ActivityEntry {
  const record = response.expansion
  const warnings = record.warnings.length
    ? ` · ${plural(record.warnings.length, 'warning')}`
    : ''
  switch (response.status) {
    case 'completed':
      return entry('expand-result', 'Branch expanded', {
        detail: `“${nodeLabel}”: +${plural(record.added_node_ids.length, 'node')}, ${plural(
          record.new_source_ids.length,
          'new source',
        )}${record.web_research ? ' · web research' : ' · reused indexed evidence'}${warnings}`,
        tone: 'success',
      })
    case 'no_new_findings':
      return entry('expand-result', 'No new findings for branch', {
        detail: `“${nodeLabel}”: evidence did not support additional nodes${warnings}`,
        tone: 'warning',
      })
    case 'duplicate':
      return entry('expand-result', 'Already expanded', {
        detail: `“${nodeLabel}” was expanded with the same instructions before`,
      })
    case 'failed':
      return entry('expand-result', 'Branch expansion failed', {
        detail: record.error ?? undefined,
        tone: 'danger',
      })
  }
}

/** Timeline for a reopened session, built only from stored timestamps/records. */
export function activityFromRecord(session: ResearchSession): ActivityEntry[] {
  const items: ActivityEntry[] = [
    entry('session', 'Session created', { at: session.created_at, origin: 'record' }),
  ]
  const meta = session.completion_metadata
  const researchMeta = session.research_metadata
  items.push(
    entry('request', 'Research requested', {
      at: session.created_at,
      origin: 'record',
      detail: `${session.request.depth} depth · up to ${session.request.max_refinements} refinement ${session.request.max_refinements === 1 ? 'pass' : 'passes'}`,
    }),
  )
  if (typeof researchMeta.provider_used === 'string') {
    items.push(
      entry('research', 'Search scope applied', {
        at: session.completed_at ?? session.updated_at,
        origin: 'record',
        detail: `${researchMeta.provider_used} provider · domain filter: ${String(researchMeta.domain_filter ?? 'not requested')} · date filter: ${String(researchMeta.date_filter ?? 'not requested')}`,
      }),
    )
  }
  const limitations = researchMeta.limitations
  if (Array.isArray(limitations)) {
    for (const limitation of limitations) {
      if (typeof limitation === 'string') {
        items.push(
          entry('warning', 'Research scope limitation', {
            at: session.completed_at ?? session.updated_at,
            origin: 'record',
            tone: 'warning',
            detail: limitation,
          }),
        )
      }
    }
  }
  if (meta.critic_decision === 'accept' || meta.critic_decision === 'revise') {
    items.push(
      entry('critic', meta.critic_decision === 'accept' ? 'Critic accepted findings' : 'Critic review completed', {
        at: session.completed_at ?? session.updated_at,
        origin: 'record',
        tone: meta.critic_decision === 'accept' ? 'success' : 'warning',
        detail: `After ${plural(Number(meta.refinement_iterations ?? 0), 'refinement')}`,
      }),
    )
  }
  if (session.completed_at) {
    const sources = Number(meta.source_count ?? session.sources.length)
    const evidence = Number(meta.evidence_count ?? session.evidence.length)
    const findings = Number(meta.finding_count ?? session.final_synthesis.length)
    items.push(
      entry('completed', 'Research completed', {
        at: session.completed_at,
        origin: 'record',
        tone: 'success',
        detail: `${plural(sources, 'source')} · ${plural(evidence, 'passage')} · ${plural(
          findings,
          'finding',
        )}`,
      }),
    )
  }
  for (const record of session.expansions) {
    const tone =
      record.status === 'completed'
        ? 'success'
        : record.status === 'failed'
          ? 'danger'
          : 'warning'
    items.push(
      entry('expand-result', `Branch expansion ${record.status.replace(/_/g, ' ')}`, {
        at: record.completed_at ?? record.started_at,
        origin: 'record',
        tone,
        detail:
          record.status === 'failed'
            ? (record.error ?? undefined)
            : `+${plural(record.added_node_ids.length, 'node')} · ${plural(
                record.new_source_ids.length,
                'new source',
              )}`,
      }),
    )
  }
  if (session.status === 'cancelled') {
    items.push(
      entry('failed', 'Research stopped', {
        at: session.updated_at,
        origin: 'record',
        tone: 'warning',
        detail: session.errors.join('; ') || undefined,
      }),
    )
  }
  if (session.status === 'failed') {
    items.push(
      entry('failed', 'Research failed', {
        at: session.updated_at,
        origin: 'record',
        tone: 'danger',
        detail: session.errors.join('; ') || undefined,
      }),
    )
  }
  const time = (value: string) => toDate(value)?.getTime() ?? 0
  return items.sort((a, b) => time(a.at) - time(b.at))
}
