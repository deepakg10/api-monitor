import type { Monitor } from './api'

export function ms(value: number | null): string {
  if (value === null) return 'No data'
  return value < 1000 ? `${Math.round(value)} ms` : `${(value / 1000).toFixed(2)} s`
}

export function time(seconds: number, long = true): string {
  return new Date(seconds * 1000).toLocaleString('en-GB', {
    ...(long ? { day: 'numeric', month: 'short' } : {}),
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function duration(seconds: number): string {
  const minutes = Math.max(1, Math.round(seconds / 60))
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`
  return `${Math.floor(hours / 24)} days`
}

export function niceMax(value: number): number {
  if (value <= 10) return 10
  const power = 10 ** Math.floor(Math.log10(value))
  return [1, 2, 4, 6, 8, 10].map((m) => m * power).find((n) => n >= value)!
}

/** The sentence at the top of the page. Paused monitors are left out. */
export function headline(monitors: Monitor[]): { text: string; tone: 'up' | 'down' | 'idle' } {
  const active = monitors.filter((m) => m.enabled)
  const down = active.filter((m) => m.state === 'down')
  if (monitors.length === 0) return { text: 'Nothing to watch yet', tone: 'idle' }
  if (active.length === 0) return { text: 'All monitors are paused', tone: 'idle' }
  if (down.length === 1) return { text: `${down[0]!.name} is down`, tone: 'down' }
  if (down.length > 1) return { text: `${down.length} of ${active.length} services are down`, tone: 'down' }
  if (active.every((m) => m.state === 'unknown')) return { text: 'Waiting for the first check', tone: 'idle' }
  return { text: active.length === 1 ? `${active[0]!.name} is up` : 'Everything is up', tone: 'up' }
}
