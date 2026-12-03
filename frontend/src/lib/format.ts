const RELATIVE = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
const DATE = new Intl.DateTimeFormat(undefined, {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
})
const TIME = new Intl.DateTimeFormat(undefined, {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
})

/** Backend datetimes are UTC; Pydantic may emit them with or without "Z". */
export function toDate(value: string | null | undefined): Date | null {
  if (!value) return null
  const hasZone = /[zZ]|[+-]\d\d:?\d\d$/.test(value)
  const date = new Date(hasZone ? value : `${value}Z`)
  return Number.isNaN(date.getTime()) ? null : date
}

export function relativeTime(value: string | null | undefined, now = Date.now()) {
  const date = toDate(value)
  if (!date) return '—'
  const seconds = Math.round((date.getTime() - now) / 1000)
  const abs = Math.abs(seconds)
  if (abs < 45) return 'just now'
  if (abs < 3600) return RELATIVE.format(Math.round(seconds / 60), 'minute')
  if (abs < 86400) return RELATIVE.format(Math.round(seconds / 3600), 'hour')
  if (abs < 86400 * 7) return RELATIVE.format(Math.round(seconds / 86400), 'day')
  return DATE.format(date)
}

export function shortDate(value: string | null | undefined) {
  const date = toDate(value)
  return date ? DATE.format(date) : '—'
}

export function clockTime(value: string | number | Date) {
  return TIME.format(new Date(value))
}

export function duration(start: string | null, end: string | null) {
  const a = toDate(start)
  const b = toDate(end)
  if (!a || !b) return null
  const seconds = Math.max(0, Math.round((b.getTime() - a.getTime()) / 1000))
  if (seconds < 60) return `${seconds}s`
  return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, '0')}s`
}

/** Scores arrive as 0–1 floats from the model; show them as given. */
export function score(value: number | null | undefined) {
  return typeof value === 'number' ? value.toFixed(2) : '—'
}

export function plural(count: number, word: string, many = `${word}s`) {
  return `${count} ${count === 1 ? word : many}`
}
