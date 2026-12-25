import { useEffect, useState } from 'react'
import { api, type History, type Monitor } from './api'
import { LatencyChart, Strip } from './charts'
import { duration, ms, time } from './format'
import { MonitorForm } from './MonitorForm'

const PERIODS: [number, string][] = [
  [1, '1 hour'],
  [24, '24 hours'],
  [168, '7 days'],
  [720, '30 days'],
]

function State({ monitor }: { monitor: Monitor }) {
  const [style, text] = !monitor.enabled
    ? ['idle', 'Paused']
    : ({ up: ['up', 'Up'], down: ['down', 'Down'], unknown: ['idle', 'Waiting'] } as const)[monitor.state]
  return (
    <span className={`state state-${style}`}>
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <circle cx="8" cy="8" r="8" />
        <path d={style === 'up' ? 'M4.5 8.5 7 11l4.5-5.5' : style === 'down' ? 'm5 5 6 6m0-6-6 6' : 'M5 8h6'} />
      </svg>
      {text}
    </span>
  )
}

interface Props {
  monitor: Monitor
  open: boolean
  onToggle: () => void
  onChanged: () => Promise<void>
}

export function MonitorRow({ monitor, open, onToggle, onChanged }: Props) {
  return (
    <li className={open ? 'monitor open' : 'monitor'}>
      <button className="row" aria-expanded={open} onClick={onToggle}>
        <State monitor={monitor} />
        <span className="name">{monitor.name}<small>{monitor.url}</small></span>
        <Strip checks={monitor.recent} />
        <span className="figure">{monitor.uptime_24h === null ? 'No data' : `${monitor.uptime_24h}%`}<small>up, last 24 h</small></span>
        <span className="figure">{ms(monitor.average_ms)}<small>average</small></span>
      </button>
      {open && <Details monitor={monitor} onChanged={onChanged} />}
    </li>
  )
}

function Details({ monitor, onChanged }: { monitor: Monitor; onChanged: () => Promise<void> }) {
  const [hours, setHours] = useState(24)
  const [history, setHistory] = useState<History | null>(null)
  const [mode, setMode] = useState<'view' | 'edit' | 'delete'>('view')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let current = true // ignore answers that arrive after the period has changed
    api.history(monitor.id, hours).then(
      (h) => current && setHistory(h),
      (e: Error) => current && setError(e.message),
    )
    return () => { current = false }
  }, [monitor.id, monitor.last_checked_at, hours])

  async function act(action: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await action()
      await onChanged()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (mode === 'edit') {
    return (
      <div className="details">
        <MonitorForm
          monitor={monitor}
          onCancel={() => setMode('view')}
          onSave={async (data) => { await api.change(monitor.id, data); await onChanged(); setMode('view') }}
        />
      </div>
    )
  }

  return (
    <div className="details">
      <div className="toolbar">
        <div className="periods" role="group" aria-label="Period">
          {PERIODS.map(([value, text]) => (
            <button key={value} aria-pressed={hours === value} onClick={() => setHours(value)}>{text}</button>
          ))}
        </div>
        {mode === 'delete' ? (
          <div className="buttons">
            <span>Delete this monitor and its history?</span>
            <button className="danger" disabled={busy} onClick={() => act(() => api.remove(monitor.id))}>Delete</button>
            <button className="quiet" onClick={() => setMode('view')}>Keep</button>
          </div>
        ) : (
          <div className="buttons">
            <button className="quiet" disabled={busy} onClick={() => act(() => api.check(monitor.id))}>Check now</button>
            <button className="quiet" disabled={busy} onClick={() => act(() => api.change(monitor.id, { ...monitor, enabled: !monitor.enabled }))}>
              {monitor.enabled ? 'Pause' : 'Resume'}
            </button>
            <button className="quiet" onClick={() => setMode('edit')}>Edit</button>
            <button className="quiet" onClick={() => setMode('delete')}>Delete</button>
          </div>
        )}
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      {history && (
        <>
          <h3>Response time</h3>
          <LatencyChart slots={history.slots} />
          <div className="columns">
            <div>
              <h3>Outages</h3>
              {history.incidents.length === 0 && <p className="muted">None in this period.</p>}
              <ul className="plain">
                {history.incidents.map((i) => (
                  <li key={i.started_at}>
                    <strong>{i.reason}</strong>
                    <span>{time(i.started_at)}, {i.ended_at ? `lasted ${duration(i.ended_at - i.started_at)}` : 'still going on'}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h3>Answers received</h3>
              <ul className="plain">
                {history.answers.map((a) => (
                  <li key={a.answer}>
                    <strong>{/^\d+$/.test(a.answer) ? `HTTP ${a.answer}` : a.answer}</strong>
                    <span>{a.count.toLocaleString('en')} {a.count === 1 ? 'time' : 'times'}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
