import { useEffect, useState } from 'react'
import './styles.css'
import { getMe, getPrincipals, setUser } from './api'
import Chat from './components/Chat'
import { Audit, Documents, Radar, Tools } from './components/Panels'
import NotFound from './components/NotFound'
import Trace from './components/Trace'

const SIDE_TABS = [
  { id: 'trace', label: 'Tool trace' },
  { id: 'tools', label: 'Tools' },
  { id: 'docs', label: 'Sources' },
  { id: 'radar', label: 'Ops radar' },
  { id: 'audit', label: 'Audit log' },
]

export default function App() {
  const [principals, setPrincipals] = useState([])
  const [userId, setUserId] = useState(null)
  const [me, setMe] = useState(null)
  const [tab, setTab] = useState('trace')
  const [trace, setTrace] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  // One screen, one route. Anything else is a typo or a dead link, and saying so
  // beats silently rendering the home screen.
  const [path, setPath] = useState(window.location.pathname)

  useEffect(() => {
    getPrincipals()
      .then((body) => {
        setPrincipals(body.principals)
        const first = body.principals[0]
        if (first) {
          setUser(first.user_id)
          setUserId(first.user_id)
        }
      })
      .catch((err) => setError(err.message))
  }, [])

  useEffect(() => {
    if (!userId) return
    setUser(userId)
    setTrace([])
    getMe().then(setMe).catch((err) => setError(err.message))
  }, [userId])

  if (path !== '/' && path !== '') {
    return (
      <NotFound
        path={path}
        onHome={() => {
          window.history.pushState({}, '', '/')
          setPath('/')
        }}
      />
    )
  }

  if (error) {
    return (
      <div style={{ padding: '48px 32px', maxWidth: 560, margin: '0 auto' }}>
        <h2 style={{ fontSize: 22 }}>Could not start</h2>
        <p style={{ color: 'var(--text-dim)' }}>{error}</p>
        <p style={{ color: 'var(--text-dim)', fontSize: 13 }}>
          If the databases are missing, run <code>make data</code> and reload.
        </p>
        <button className="primary" onClick={() => window.location.reload()}>
          Retry
        </button>
      </div>
    )
  }

  if (!me) {
    return (
      <div className="empty" style={{ paddingTop: 80 }}>
        <span className="spin" /> <span style={{ marginLeft: 8 }}>Loading the pack…</span>
      </div>
    )
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          ParcelPilot Support Agent
          <small>
            {me
              ? `${me.account?.name || 'All accounts'} · snapshot ${me.snapshot_at}`
              : 'loading…'}
          </small>
        </div>

        <div className="switcher">
          <label htmlFor="principal" style={{ fontSize: 12, color: 'var(--text-dim)' }}>
            Signed in as
          </label>
          <select
            id="principal"
            value={userId || ''}
            onChange={(e) => setUserId(e.target.value)}
          >
            {principals.map((p) => (
              <option key={p.user_id} value={p.user_id}>
                {p.display_name} — {p.role}
                {p.account_id ? ` (${p.account_id})` : ' (all accounts)'}
              </option>
            ))}
          </select>
        </div>
      </header>

      <div className="panes">
        <main className="pane-main">
          <Chat me={me} onTrace={setTrace} onBusy={setBusy} />
        </main>

        <aside className="pane-side">
          <div className="pane-head">
            <div className="tabs">
              {SIDE_TABS.map((t) => (
                <button
                  key={t.id}
                  aria-selected={tab === t.id}
                  onClick={() => setTab(t.id)}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          <div className="pane-body">
            {tab === 'trace' && <Trace calls={trace} running={busy} />}
            {tab === 'tools' && me && <Tools me={me} />}
            {tab === 'docs' && me && <Documents me={me} />}
            {tab === 'radar' && me && <Radar me={me} />}
            {tab === 'audit' && me && <Audit me={me} />}
          </div>
        </aside>
      </div>
    </div>
  )
}
