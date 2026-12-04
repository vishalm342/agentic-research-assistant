import { auth } from '../auth/firebase'
import { SseParser } from './sse'
import type {
  BranchExpansionRequest,
  BranchExpansionResponse,
  ResearchRequest,
  ResearchSession,
  StreamEvent,
} from './types'

/**
 * Thin HTTP layer for the Arbor backend. Every request goes through
 * `request()`, which attaches the signed-in user's Firebase ID token.
 */
const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  let message = `${response.status} ${response.statusText}`.trim()
  try {
    const body = await response.json()
    if (typeof body?.detail === 'string') message = body.detail
    else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
      message = body.detail.map((d: { msg: string }) => d.msg).join('; ')
    }
  } catch {
    /* body was not JSON */
  }
  return new ApiError(response.status, message)
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  let response: Response
  let token: string | undefined
  try {
    // Cached by Firebase and refreshed automatically shortly before expiry.
    token = await auth?.currentUser?.getIdToken()
  } catch {
    throw new ApiError(401, 'Your session has expired. Sign in again.')
  }
  try {
    response = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...init.headers,
      },
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the Arbor backend. Is it running?')
  }
  if (!response.ok) throw await errorFrom(response)
  return response
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json() as Promise<T>
}

export const api = {
  listSessions(limit = 50, offset = 0): Promise<ResearchSession[]> {
    return json(`/api/research?limit=${limit}&offset=${offset}`)
  },

  getSession(sessionId: string): Promise<ResearchSession> {
    return json(`/api/research/${encodeURIComponent(sessionId)}`)
  },

  cancelSession(sessionId: string): Promise<ResearchSession> {
    return json(`/api/research/${encodeURIComponent(sessionId)}/cancel`, { method: 'POST' })
  },

  renameSession(sessionId: string, title: string): Promise<ResearchSession> {
    return json(`/api/research/${encodeURIComponent(sessionId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    })
  },

  async deleteSession(sessionId: string): Promise<void> {
    await request(`/api/research/${encodeURIComponent(sessionId)}`, { method: 'DELETE' })
  },

  expandBranch(body: BranchExpansionRequest): Promise<BranchExpansionResponse> {
    return json('/api/research/expand', {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },

  async ready(): Promise<boolean> {
    try {
      await request('/ready')
      return true
    } catch {
      return false
    }
  },

  /**
   * POST /api/research/stream. The endpoint is a POST, so EventSource cannot
   * be used; the body is read incrementally and parsed as SSE.
   */
  async streamResearch(
    body: ResearchRequest,
    onEvent: (event: StreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const response = await request('/api/research/stream', {
      method: 'POST',
      body: JSON.stringify(body),
      headers: { Accept: 'text/event-stream' },
      signal,
    })
    if (!response.body) throw new ApiError(0, 'Streaming is not supported')
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    const parser = new SseParser()
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      for (const event of parser.push(value)) onEvent(event)
    }
  },
}
