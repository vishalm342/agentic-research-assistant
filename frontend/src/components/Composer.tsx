import { AlertCircle, ArrowRight, ChevronRight, CornerDownLeft, X } from 'lucide-react'
import { useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import type { Depth, ResearchRequest } from '../api/types'
import { useWorkspace } from '../state/workspace'
import { Spinner } from './ui'

const MAX_ITEMS = 20 // ResearchConstraints list limit in contracts.py

// Topics from the project's evaluation matrix (PLAN.md §6).
const EXAMPLES = [
  'How does RAG reduce unsupported answers, and where can it still fail?',
  'Compare dense, sparse, and hybrid retrieval.',
  'How might generative AI change customer-support operations?',
]

function TagField({
  label,
  hint,
  values,
  onChange,
  placeholder,
  validate,
  disabled = false,
}: {
  label: string
  hint?: string
  values: string[]
  onChange: (next: string[]) => void
  placeholder: string
  validate?: (value: string) => string | null
  disabled?: boolean
}) {
  const id = useId()
  const [draft, setDraft] = useState('')
  const [error, setError] = useState<string | null>(null)

  const commit = () => {
    const value = draft.trim().replace(/,$/, '')
    if (!value) return
    const problem = validate?.(value) ?? null
    if (problem) return setError(problem)
    if (values.length >= MAX_ITEMS) return setError(`Up to ${MAX_ITEMS} items`)
    if (!values.includes(value)) onChange([...values, value])
    setDraft('')
    setError(null)
  }

  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault()
      commit()
    } else if (e.key === 'Backspace' && !draft && values.length) {
      onChange(values.slice(0, -1))
    }
  }

  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>
        {label}
      </label>
      <div className="tag-input">
        {values.map((value) => (
          <span className="tag" key={value}>
            {value}
            <button
              type="button"
              aria-label={`Remove ${value}`}
              disabled={disabled}
              onClick={() => onChange(values.filter((v) => v !== value))}
            >
              <X size={11} />
            </button>
          </span>
        ))}
        <input
          id={id}
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value)
            setError(null)
          }}
          onKeyDown={onKey}
          onBlur={commit}
          placeholder={values.length ? '' : placeholder}
          disabled={disabled}
        />
      </div>
      {error ? (
        <span className="field-error">
          <AlertCircle size={12} />
          {error}
        </span>
      ) : (
        hint && <span className="field-hint">{hint}</span>
      )}
    </div>
  )
}

const DOMAIN = /^(?:\*\.)?(?:[a-z0-9-]+\.)+[a-z]{2,}$/i

export function Composer({ initialTopic }: { initialTopic?: string }) {
  const { state, startResearch, closeComposer } = useWorkspace()
  const [topic, setTopic] = useState(initialTopic ?? '')
  const [depth, setDepth] = useState<Depth>('medium')
  const [refineOpen, setRefineOpen] = useState(false)
  const [domains, setDomains] = useState<string[]>([])
  const [sources, setSources] = useState<string[]>([])
  const [aspects, setAspects] = useState<string[]>([])
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [refinements, setRefinements] = useState(1)
  const refinementCap = { shallow: 1, medium: 2, deep: 3 }[depth]
  const [touched, setTouched] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const textRef = useRef<HTMLTextAreaElement>(null)

  const trimmed = topic.trim()
  const topicError =
    trimmed.length === 0
      ? 'Enter a research topic'
      : trimmed.length < 3
        ? 'Use at least 3 characters'
        : trimmed.length > 500
          ? 'Keep the topic under 500 characters'
          : null
  const dateError =
    startDate && endDate && startDate > endDate ? 'Start date must be before end date' : null
  const canGoBack = Boolean(state.selectedId)

  const submit = async (e?: FormEvent) => {
    e?.preventDefault()
    setTouched(true)
    if (topicError || dateError || submitting) {
      if (topicError) textRef.current?.focus()
      return
    }
    const request: ResearchRequest = {
      topic: trimmed,
      depth,
      max_refinements: refinements,
      constraints: {
        domains,
        sources,
        aspects,
        start_date: startDate || null,
        end_date: endDate || null,
      },
    }
    setSubmitting(true)
    setSubmitError(null)
    try {
      await startResearch(request)
    } catch (error) {
      setSubmitError(error instanceof Error ? error.message : 'Could not start research')
    } finally {
      setSubmitting(false)
    }
  }

  const constraintCount =
    domains.length + sources.length + aspects.length + (startDate ? 1 : 0) + (endDate ? 1 : 0)

  return (
    <div className="composer-wrap">
      <form className="composer" onSubmit={submit} noValidate>
        <div className="composer-hero">
          <span className="eyebrow">New research</span>
          <h2>What do you want to understand?</h2>
          <p>
            Arbor searches the web, grounds every finding in retrieved passages, and organizes
            them into a knowledge tree you can deepen branch by branch.
          </p>
        </div>

        <div className="prompt-box" data-invalid={touched && Boolean(topicError)}>
          <label htmlFor="topic" className="sr-only">
            Research topic
          </label>
          <textarea
            id="topic"
            ref={textRef}
            value={topic}
            autoFocus
            rows={3}
            maxLength={600}
            onChange={(e) => {
              setTopic(e.target.value)
              setSubmitError(null)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) void submit()
            }}
            placeholder="e.g. How do retrieval-augmented systems handle conflicting sources?"
            aria-invalid={touched && Boolean(topicError)}
            aria-describedby="topic-help"
            disabled={submitting}
          />
          <div className="prompt-foot">
            <div className="prompt-foot-left">
              <span className="field-label" id="depth-label">
                Depth
              </span>
              <div className="segmented" role="radiogroup" aria-labelledby="depth-label">
                {(['shallow', 'medium', 'deep'] as Depth[]).map((value) => (
                  <button
                    type="button"
                    key={value}
                    role="radio"
                    aria-checked={depth === value}
                    onClick={() => {
                      setDepth(value)
                      setRefinements(Math.min(refinements, { shallow: 1, medium: 2, deep: 3 }[value]))
                    }}
                  >
                    {value[0].toUpperCase() + value.slice(1)}
                  </button>
                ))}
              </div>
              <span className="field-hint depth-hint">Depth changes the source, evidence, and retrieval budgets.</span>
              <span className="counter" id="topic-help">
                {trimmed.length}/500
              </span>
            </div>
          </div>
        </div>

        <div className="composer-actions">
          {canGoBack && (
            <button type="button" className="btn btn-secondary" onClick={closeComposer}>
              Back to session
            </button>
          )}
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? (
              <>
                <Spinner small /> Starting…
              </>
            ) : (
              <>
                Start research
                <kbd style={{ color: 'inherit', borderColor: 'rgba(5,33,25,.35)' }}>
                  <CornerDownLeft size={10} />
                </kbd>
              </>
            )}
          </button>
        </div>

        {touched && topicError && (
          <span className="field-error" role="alert">
            <AlertCircle size={13} />
            {topicError}
          </span>
        )}
        {submitError && (
          <div className="banner" data-tone="danger" role="alert">
            <AlertCircle size={15} />
            <div className="banner-body">
              <strong>Research could not start.</strong> {submitError}
            </div>
          </div>
        )}
        {submitting && (
          <div className="banner" data-tone="info" role="status">
            <Spinner small />
            <div className="banner-body">
              Waiting for the backend to create the session. The workspace opens as soon as the
              first event arrives.
            </div>
          </div>
        )}

        <div>
          <button
            type="button"
            className="disclosure"
            aria-expanded={refineOpen}
            aria-controls="refine"
            onClick={() => setRefineOpen((v) => !v)}
          >
            <ChevronRight size={14} />
            Refine sources and scope
            {constraintCount > 0 && <span className="chip">{constraintCount} set</span>}
          </button>
        </div>

        {refineOpen && (
          <div className="refine" id="refine">
            <TagField
              label="Preferred domains"
              hint="Results are restricted to these domains, including subdomains."
              values={domains}
              onChange={setDomains}
              placeholder="arxiv.org, nature.com"
              validate={(v) => (DOMAIN.test(v) ? null : 'Enter a domain like example.org')}
            />
            <TagField
              label="Preferred sources"
              hint="Used as a discovery hint; source type is not independently verified."
              values={sources}
              onChange={setSources}
              placeholder="Peer-reviewed papers"
            />
            <div className="field">
              <span className="field-label" id="range-label">
                Time range
              </span>
              <div className="range" role="group" aria-labelledby="range-label">
                <input
                  className="input"
                  type="date"
                  aria-label="Start date"
                  value={startDate}
                  max={endDate || undefined}
                  onChange={(e) => setStartDate(e.target.value)}
                />
                <span>–</span>
                <input
                  className="input"
                  type="date"
                  aria-label="End date"
                  value={endDate}
                  min={startDate || undefined}
                  onChange={(e) => setEndDate(e.target.value)}
                />
              </div>
              {dateError ? (
                <span className="field-error">
                  <AlertCircle size={12} />
                  {dateError}
                </span>
              ) : (
                <span className="field-hint">Only results with a known publication date inside this range are kept.</span>
              )}
            </div>
            <TagField
              label="Aspects to investigate"
              hint="Added to the search query"
              values={aspects}
              onChange={setAspects}
              placeholder="limitations, cost, evaluation"
            />
            <div className="field field-wide">
              <span className="field-label" id="ref-label">
                Critic refinement passes
              </span>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <div className="segmented" role="radiogroup" aria-labelledby="ref-label">
                  {[0, 1, 2, 3].map((n) => (
                    <button
                      type="button"
                      key={n}
                      role="radio"
                      aria-checked={refinements === n}
                      disabled={n > refinementCap}
                      onClick={() => setRefinements(n)}
                    >
                      {n}
                    </button>
                  ))}
                </div>
                <span className="field-hint">
                  Up to {refinementCap} extra Critic-directed research {refinementCap === 1 ? 'pass' : 'passes'} at this depth.
                </span>
              </div>
            </div>
          </div>
        )}

        {!submitting && !trimmed && (
          <div className="examples">
            <span className="field-label">Try a question</span>
            <div className="example-list">
              {EXAMPLES.map((example) => (
                <button
                  type="button"
                  className="example"
                  key={example}
                  onClick={() => {
                    setTopic(example)
                    textRef.current?.focus()
                  }}
                >
                  <ArrowRight size={14} />
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
      </form>
    </div>
  )
}
