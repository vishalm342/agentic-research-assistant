import type { ReactNode } from 'react'
import type { SessionStatus } from '../api/types'
import { STATUS } from '../lib/status'

export function BrandMark({ size = 16 }: { size?: number }) {
  // A trunk splitting into branches: the tree grows with each question.
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M12 21V11m0 0c0-3 -2.2-5.2-5.5-5.5M12 11c0-3.4 2.4-6 6-6M12 15.5c0-1.9 1.6-3.4 3.6-3.5"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <circle cx="6.5" cy="5.5" r="1.9" fill="currentColor" />
      <circle cx="18" cy="5" r="1.9" fill="currentColor" />
      <circle cx="15.8" cy="12" r="1.6" fill="currentColor" />
    </svg>
  )
}

export function StatusBadge({
  status,
  label,
}: {
  status: SessionStatus | 'disconnected'
  label?: string
}) {
  const meta =
    status === 'disconnected'
      ? { label: 'Stream closed', tone: 'warning' }
      : (STATUS[status] ?? { label: status, tone: 'default' })
  return (
    <span className="status" data-tone={meta.tone}>
      <span className="dot" aria-hidden />
      {label ?? meta.label}
    </span>
  )
}

export function Spinner({ small }: { small?: boolean }) {
  return <span className={small ? 'spinner spinner-sm' : 'spinner'} role="status" aria-label="Loading" />
}

export function EmptyState({
  icon,
  title,
  children,
  action,
}: {
  icon: ReactNode
  title: string
  children?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="empty">
      <div className="empty-icon">{icon}</div>
      <h2>{title}</h2>
      {children && <p>{children}</p>}
      {action}
    </div>
  )
}

export function Meter({
  label,
  value,
  kind,
}: {
  label: string
  value: number
  kind: 'relevance' | 'confidence'
}) {
  const pct = Math.round(Math.min(1, Math.max(0, value)) * 100)
  return (
    <div className="score">
      <div className="score-top">
        <span>{label}</span>
        <b>{value.toFixed(2)}</b>
      </div>
      <div
        className="meter"
        data-kind={kind}
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={1}
        aria-valuenow={value}
      >
        <span style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

export function ConfidenceMini({ value }: { value: number }) {
  return (
    <span className="mm-score" title={`Confidence ${value.toFixed(2)} (model-reported)`}>
      <span className="conf-bar" aria-hidden>
        <span style={{ width: `${Math.round(Math.min(1, Math.max(0, value)) * 100)}%` }} />
      </span>
      {value.toFixed(2)}
    </span>
  )
}

export function SourceAvatar({ host }: { host: string }) {
  return <span className="source-avatar" aria-hidden>{host.replace(/^www\./, '').slice(0, 2)}</span>
}
