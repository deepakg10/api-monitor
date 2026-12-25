export interface Check {
  at: number
  ok: boolean
  status_code: number | null
  latency_ms: number | null
  error: string | null
}

export interface MonitorInput {
  name: string
  url: string
  method: 'GET' | 'HEAD'
  expected_status: number | null
  interval_seconds: number
  timeout_seconds: number
  enabled: boolean
}

export interface Monitor extends MonitorInput {
  id: number
  state: 'unknown' | 'up' | 'down'
  last_checked_at: number | null
  uptime_24h: number | null
  average_ms: number | null
  p95_ms: number | null
  recent: Check[]
}

export interface Slot {
  at: number
  average_ms: number | null
  p95_ms: number | null
  failed: number
  checks: number
}

export interface History {
  hours: number
  slots: Slot[]
  answers: { answer: string; count: number }[]
  incidents: { started_at: number; ended_at: number | null; reason: string }[]
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

async function request<T>(method: string, path: string, data?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch('/api' + path, {
      method,
      headers: {
        'X-Requested-With': 'app',
        ...(data === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    })
  } catch {
    throw new ApiError('Could not reach the server. Check that the backend is running.', 0)
  }
  if (response.status === 204) return undefined as T
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = body?.detail
    // Validation problems arrive as a list. Show the first one.
    const text = Array.isArray(detail) ? String(detail[0]?.msg ?? '').replace('Value error, ', '') : detail
    throw new ApiError(text || `The server returned an error (${response.status}).`, response.status)
  }
  return body as T
}

export const api = {
  login: (password: string) => request<void>('POST', '/login', { password }),
  logout: () => request<void>('POST', '/logout'),
  list: () => request<{ monitors: Monitor[]; alerts_enabled: boolean }>('GET', '/monitors'),
  add: (data: MonitorInput) => request<Monitor>('POST', '/monitors', data),
  change: (id: number, data: MonitorInput) => request<Monitor>('PUT', `/monitors/${id}`, data),
  remove: (id: number) => request<void>('DELETE', `/monitors/${id}`),
  check: (id: number) => request<Monitor>('POST', `/monitors/${id}/check`),
  history: (id: number, hours: number) => request<History>('GET', `/monitors/${id}/history?hours=${hours}`),
}
