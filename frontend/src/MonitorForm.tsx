import { useState, type FormEvent } from 'react'
import type { Monitor, MonitorInput } from './api'

const INTERVALS: [number, string][] = [
  [30, '30 seconds'],
  [60, '1 minute'],
  [300, '5 minutes'],
  [900, '15 minutes'],
  [3600, '1 hour'],
]

interface Props {
  monitor?: Monitor
  onSave: (data: MonitorInput) => Promise<void>
  onCancel: () => void
}

export function MonitorForm({ monitor, onSave, onCancel }: Props) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const interval = monitor?.interval_seconds ?? 60

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const status = String(form.get('expected_status')).trim()
    setBusy(true)
    setError('')
    try {
      await onSave({
        name: String(form.get('name')),
        url: String(form.get('url')),
        method: form.get('method') as 'GET' | 'HEAD',
        expected_status: status ? Number(status) : null,
        interval_seconds: Number(form.get('interval_seconds')),
        timeout_seconds: Number(form.get('timeout_seconds')),
        enabled: monitor?.enabled ?? true,
      })
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  return (
    <form className="monitor-form" onSubmit={submit}>
      <label>Name<input name="name" required maxLength={80} defaultValue={monitor?.name} autoFocus /></label>
      <label className="wide">Address<input name="url" type="url" required maxLength={2000} placeholder="https://api.example.com/health" defaultValue={monitor?.url} /></label>
      <label>
        Check every
        <select name="interval_seconds" defaultValue={interval}>
          {!INTERVALS.some(([v]) => v === interval) && <option value={interval}>{interval} seconds</option>}
          {INTERVALS.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
      </label>
      <label>Method<select name="method" defaultValue={monitor?.method ?? 'GET'}><option>GET</option><option>HEAD</option></select></label>
      <label>Expected status<input name="expected_status" type="number" min={100} max={599} placeholder="Any 2xx or 3xx" defaultValue={monitor?.expected_status ?? ''} /></label>
      <label>Give up after (seconds)<input name="timeout_seconds" type="number" min={1} max={60} required defaultValue={monitor?.timeout_seconds ?? 10} /></label>
      {error && <p role="alert" className="error">{error}</p>}
      <div className="buttons">
        <button disabled={busy}>{monitor ? 'Save changes' : 'Add monitor'}</button>
        <button type="button" className="quiet" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}
