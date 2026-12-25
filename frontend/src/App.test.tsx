import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { History, Monitor } from './api'
import App from './App'
import { LatencyChart } from './charts'
import { duration, headline, ms, niceMax } from './format'

const T = 1_800_000_000
const shop: Monitor = {
  id: 1, name: 'Shop', url: 'https://shop.example/health', method: 'GET', expected_status: null,
  interval_seconds: 45, timeout_seconds: 10, enabled: true, state: 'up', last_checked_at: T,
  uptime_24h: 99.5, average_ms: 120, p95_ms: 300,
  recent: [
    { at: T, ok: true, status_code: 200, latency_ms: 100, error: null },
    { at: T + 60, ok: false, status_code: null, latency_ms: null, error: 'Could not connect' },
  ],
}
const history: History = {
  hours: 24,
  slots: [
    { at: T, average_ms: 100, p95_ms: 200, failed: 0, checks: 4 },
    { at: T + 60, average_ms: null, p95_ms: null, failed: 2, checks: 2 },
    { at: T + 120, average_ms: 110, p95_ms: 210, failed: 0, checks: 4 },
  ],
  answers: [{ answer: '200', count: 8 }, { answer: 'Could not connect', count: 1 }],
  incidents: [{ started_at: T, ended_at: T + 300, reason: 'Could not connect' }, { started_at: T + 900, ended_at: null, reason: 'Unexpected status 500' }],
}

let monitors: Monitor[]
let answers: Record<string, { status: number; body?: unknown }>
const fetchMock = vi.fn()

beforeEach(() => {
  monitors = [shop]
  answers = {}
  fetchMock.mockReset()
  fetchMock.mockImplementation((path: string, init: RequestInit) => {
    const key = `${init.method} ${path.replace('/api', '').split('?')[0]}`
    const defaults: typeof answers = {
      'GET /monitors': { status: 200, body: { monitors, alerts_enabled: false } },
      'GET /monitors/1/history': { status: 200, body: history },
    }
    const { status, body } = answers[key] ?? defaults[key] ?? { status: 204 }
    return Promise.resolve(new Response(body === undefined ? null : JSON.stringify(body), { status }))
  })
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(cleanup)

const sent = (method: string) => fetchMock.mock.calls.filter(([, init]) => init.method === method)

async function openShop() {
  render(<App />)
  await userEvent.click(await screen.findByRole('button', { expanded: false }))
  await screen.findByText('Response time')
}

test('asks for a password and then shows the monitors', async () => {
  answers['GET /monitors'] = { status: 401, body: { detail: 'Sign in to continue.' } }
  answers['POST /login'] = { status: 401, body: { detail: 'The password is not correct.' } }
  render(<App />)
  await userEvent.type(await screen.findByLabelText('Password'), 'secret-password')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect((await screen.findByRole('alert')).textContent).toBe('The password is not correct.')
  answers = {}
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByRole('heading', { name: 'Shop is up' })).toBeTruthy()
  expect(sent('POST')[0]![1].headers['X-Requested-With']).toBe('app')
  expect(screen.getByText(/Email alerts are off/)).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
  expect(await screen.findByLabelText('Password')).toBeTruthy()
})

test('shows details, outages and another period', async () => {
  await openShop()
  expect(screen.getByRole('img', { name: 'Last 2 checks, 1 failed' })).toBeTruthy()
  expect(screen.getByText(/lasted 5 min/)).toBeTruthy()
  expect(screen.getByText(/still going on/)).toBeTruthy()
  expect(screen.getByText('HTTP 200')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: '7 days' }))
  await waitFor(() => expect(fetchMock.mock.calls.at(-1)![0]).toContain('hours=168'))
})

test('adds a monitor', async () => {
  monitors = []
  answers['POST /monitors'] = { status: 201, body: shop }
  render(<App />)
  expect(await screen.findByText('Nothing to watch yet')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Add monitor' }))
  await userEvent.type(screen.getByLabelText('Name'), 'Shop')
  await userEvent.type(screen.getByLabelText('Address'), 'https://shop.example')
  await userEvent.type(screen.getByLabelText('Expected status'), '204')
  monitors = [shop]
  await userEvent.click(screen.getByRole('button', { name: 'Add monitor' }))
  await screen.findByRole('heading', { name: 'Shop is up' })
  expect(JSON.parse(sent('POST')[0]![1].body)).toMatchObject({ name: 'Shop', expected_status: 204, interval_seconds: 60, enabled: true })
})

test('shows why a monitor was refused', async () => {
  answers['PUT /monitors/1'] = { status: 422, body: { detail: [{ msg: 'Value error, Remove the password.' }] } }
  await openShop()
  await userEvent.click(screen.getByRole('button', { name: 'Edit' }))
  await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Remove the password.')
  expect(JSON.parse(sent('PUT')[0]![1].body).interval_seconds).toBe(45)
  answers = {}
  await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  expect(await screen.findByRole('button', { name: 'Edit' })).toBeTruthy()
})

test('pauses, checks and deletes after confirmation', async () => {
  await openShop()
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }))
  expect(JSON.parse(sent('PUT')[0]![1].body).enabled).toBe(false)
  answers['POST /monitors/1/check'] = { status: 429, body: { detail: 'Too many requests.' } }
  await userEvent.click(screen.getByRole('button', { name: 'Check now' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Too many requests.')
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  expect(sent('DELETE')).toHaveLength(0)
  await userEvent.click(screen.getByRole('button', { name: 'Keep' }))
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  monitors = []
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  expect(await screen.findByText('Nothing to watch yet')).toBeTruthy()
  expect(sent('DELETE')).toHaveLength(1)
})

test('chart breaks the line at missing data and has a tooltip and table', () => {
  render(<LatencyChart slots={history.slots} />)
  const chart = screen.getByRole('img')
  expect(chart.querySelector('.line-average')!.getAttribute('d')!.match(/M/g)).toHaveLength(2)
  fireEvent.mouseEnter(chart.querySelectorAll('.hit')[1]!)
  expect(screen.getByText('2 of 2 checks failed')).toBeTruthy()
  fireEvent.mouseLeave(chart.parentElement!)
  expect(screen.queryByText('2 of 2 checks failed')).toBeNull()
  expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(4)
})

test('chart without checks', () => {
  render(<LatencyChart slots={[{ at: T, average_ms: null, p95_ms: null, failed: 0, checks: 0 }]} />)
  expect(screen.getByText('No checks in this period.')).toBeTruthy()
})

test('refreshes by itself and reports a lost connection', async () => {
  vi.useFakeTimers()
  render(<App />)
  await act(() => vi.advanceTimersByTimeAsync(10))
  fetchMock.mockRejectedValue(new TypeError())
  await act(() => vi.advanceTimersByTimeAsync(15_000))
  expect(screen.getByRole('alert').textContent).toContain('Could not reach the server')
  vi.useRealTimers()
})

test('headline describes the overall state', () => {
  const down = { ...shop, state: 'down' as const }
  expect(headline([]).tone).toBe('idle')
  expect(headline([{ ...down, enabled: false }]).text).toBe('All monitors are paused')
  expect(headline([{ ...shop, state: 'unknown' }]).text).toBe('Waiting for the first check')
  expect(headline([shop, down]).text).toBe('Shop is down')
  expect(headline([shop, down, down]).text).toBe('2 of 3 services are down')
  expect(headline([shop, shop]).text).toBe('Everything is up')
})

test('formatting helpers', () => {
  expect([null, 12.4, 1234].map(ms)).toEqual(['No data', '12 ms', '1.23 s'])
  expect([10, 3600, 5400, 86400 * 3].map(duration)).toEqual(['1 min', '1 h', '1 h 30 min', '3 days'])
  expect([3, 90, 450].map(niceMax)).toEqual([10, 100, 600])
})
