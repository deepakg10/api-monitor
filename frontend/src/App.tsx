import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, type Monitor } from './api'
import { headline } from './format'
import { MonitorForm } from './MonitorForm'
import { MonitorRow } from './MonitorRow'

const REFRESH_MS = 15_000

function Login({ onDone }: { onDone: () => void }) {
  const [error, setError] = useState('')
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const password = String(new FormData(event.currentTarget).get('password'))
    try {
      await api.login(password)
      onDone()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <main className="login">
      <h1>API Monitor</h1>
      <form onSubmit={submit}>
        <label>Password<input name="password" type="password" autoComplete="current-password" required autoFocus /></label>
        {error && <p role="alert" className="error">{error}</p>}
        <button>Sign in</button>
      </form>
    </main>
  )
}

export default function App() {
  const [signedIn, setSignedIn] = useState<boolean | null>(null)
  const [monitors, setMonitors] = useState<Monitor[]>([])
  const [alerts, setAlerts] = useState(true)
  const [openId, setOpenId] = useState<number | null>(null)
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    try {
      const data = await api.list()
      setMonitors(data.monitors)
      setAlerts(data.alerts_enabled)
      setSignedIn(true)
      setError('')
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setSignedIn(false)
      else setError((e as Error).message)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    if (!signedIn) return
    const timer = setInterval(() => void refresh(), REFRESH_MS)
    return () => clearInterval(timer)
  }, [signedIn, refresh])

  if (signedIn === false) return <Login onDone={refresh} />
  if (signedIn === null) return error ? <p role="alert" className="error page-error">{error}</p> : null

  const { text, tone } = headline(monitors)
  return (
    <>
      <header className={`banner banner-${tone}`}>
        <div>
          <p>API Monitor</p>
          <button onClick={async () => { await api.logout().catch(() => {}); setMonitors([]); setSignedIn(false) }}>Sign out</button>
        </div>
        <h1>{text}</h1>
      </header>
      <main>
        {error && <p role="alert" className="error">{error}</p>}
        <div className="main-head">
          <h2>Services</h2>
          {!adding && <button onClick={() => setAdding(true)}>Add monitor</button>}
        </div>
        {adding && (
          <MonitorForm
            onCancel={() => setAdding(false)}
            onSave={async (data) => {
              const added = await api.add(data)
              await refresh()
              setAdding(false)
              setOpenId(added.id)
            }}
          />
        )}
        {monitors.length === 0 && !adding && <p className="empty">Add the address of an API or website. It is checked on a schedule from then on.</p>}
        <ul className="monitors">
          {monitors.map((m) => (
            <MonitorRow key={m.id} monitor={m} open={openId === m.id} onToggle={() => setOpenId(openId === m.id ? null : m.id)} onChanged={refresh} />
          ))}
        </ul>
        {!alerts && <p className="muted">Email alerts are off. Set the SMTP values in the server's .env file to turn them on.</p>}
      </main>
    </>
  )
}
