import { useState } from 'react'
import type { Check, Slot } from './api'
import { ms, niceMax, time } from './format'

/** One bar per check: the height is the response time, and a failure is a full-height red bar. */
export function Strip({ checks, size = 40 }: { checks: Check[]; size?: number }) {
  const max = Math.max(1, ...checks.filter((c) => c.ok).map((c) => c.latency_ms ?? 0))
  const failed = checks.filter((c) => !c.ok).length
  return (
    <svg
      className="strip"
      viewBox={`0 0 ${size * 6} 32`}
      preserveAspectRatio="none"
      role="img"
      aria-label={`Last ${checks.length} checks, ${failed} failed`}
    >
      {checks.map((c, i) => {
        const h = c.ok ? 5 + (23 * (c.latency_ms ?? 0)) / max : 32
        return (
          <rect key={c.at} className={c.ok ? 'ok' : 'failed'} x={(size - checks.length + i) * 6} y={32 - h} width="4" height={h}>
            <title>{`${time(c.at)}: ${c.ok ? ms(c.latency_ms) : c.error}`}</title>
          </rect>
        )
      })}
    </svg>
  )
}

const WIDTH = 900
const LEFT = 60
const TOP = 12
const BASE = 190
const HEIGHT = 222

type Measure = 'average_ms' | 'p95_ms'

/** Splits the line where there is no data, so gaps are not drawn as real values. */
function linePath(slots: Slot[], measure: Measure, x: (i: number) => number, y: (v: number) => number) {
  let pen = 'M'
  return slots
    .map((s, i) => {
      const value = s[measure]
      if (value === null) {
        pen = 'M'
        return ''
      }
      const point = `${pen}${x(i).toFixed(1)} ${y(value).toFixed(1)}`
      // A point with no neighbours needs a tiny segment to be visible.
      const alone = pen === 'M' && (slots[i + 1]?.[measure] ?? null) === null
      pen = 'L'
      return alone ? `${point}h0.1` : point
    })
    .join('')
}

export function LatencyChart({ slots }: { slots: Slot[] }) {
  const [active, setActive] = useState<number | null>(null)
  if (!slots.some((s) => s.checks > 0)) return <p className="muted">No checks in this period.</p>

  const max = niceMax(Math.max(...slots.map((s) => s.p95_ms ?? 0)))
  const band = (WIDTH - LEFT) / slots.length
  const x = (i: number) => LEFT + (i + 0.5) * band
  const y = (v: number) => BASE - (v / max) * (BASE - TOP)
  const shown = active === null ? null : slots[active]!
  const ends = [0, Math.floor(slots.length / 2), slots.length - 1]

  return (
    <div className="chart">
      <p className="legend">
        <span><i className="key-average" /> Average</span>
        <span><i className="key-p95" /> 95th percentile</span>
        <span><i className="key-failed" /> Failed checks</span>
      </p>
      <div className="plot" onMouseLeave={() => setActive(null)}>
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label="Response time. The table below has the same numbers.">
          {[0, max / 2, max].map((tick) => (
            <g key={tick}>
              <line className={tick ? 'grid' : 'axis'} x1={LEFT} x2={WIDTH} y1={y(tick)} y2={y(tick)} />
              <text x={LEFT - 10} y={y(tick) + 4} textAnchor="end">{tick === 0 ? '0' : tick >= 1000 ? `${tick / 1000} s` : `${tick} ms`}</text>
            </g>
          ))}
          {slots.map((s, i) => s.failed > 0 && (
            <rect key={s.at} className="outage" x={LEFT + i * band} y={TOP} width={band} height={BASE - TOP} />
          ))}
          {active !== null && <line className="crosshair" x1={x(active)} x2={x(active)} y1={TOP} y2={BASE} />}
          <path className="line-p95" d={linePath(slots, 'p95_ms', x, y)} />
          <path className="line-average" d={linePath(slots, 'average_ms', x, y)} />
          {shown?.p95_ms != null && <circle className="dot-p95" cx={x(active!)} cy={y(shown.p95_ms)} r="5" />}
          {shown?.average_ms != null && <circle className="dot-average" cx={x(active!)} cy={y(shown.average_ms)} r="5" />}
          {ends.map((i, n) => (
            <text key={i} x={n === 0 ? LEFT : n === 2 ? WIDTH : x(i)} y={HEIGHT - 8} textAnchor={(['start', 'middle', 'end'] as const)[n]}>
              {time(slots[i]!.at)}
            </text>
          ))}
          {slots.map((s, i) => (
            <rect key={s.at} className="hit" x={LEFT + i * band} y="0" width={band} height={BASE} onMouseEnter={() => setActive(i)} />
          ))}
        </svg>
        {shown && (
          <div className="tooltip" style={{ left: `clamp(90px, ${(x(active!) / WIDTH) * 100}%, calc(100% - 90px))` }}>
            <strong>{time(shown.at)}</strong>
            <span>Average: {ms(shown.average_ms)}</span>
            <span>95th percentile: {ms(shown.p95_ms)}</span>
            <span>{shown.failed} of {shown.checks} checks failed</span>
          </div>
        )}
      </div>
      <details>
        <summary>Show as a table</summary>
        <div className="table-scroll">
          <table>
            <thead><tr><th>From</th><th>Average</th><th>95th percentile</th><th>Failed</th><th>Checks</th></tr></thead>
            <tbody>
              {slots.filter((s) => s.checks > 0).map((s) => (
                <tr key={s.at}><td>{time(s.at)}</td><td>{ms(s.average_ms)}</td><td>{ms(s.p95_ms)}</td><td>{s.failed}</td><td>{s.checks}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}
