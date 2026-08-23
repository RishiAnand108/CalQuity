import { useEffect, useState } from 'react'
import './styles.css'
import { getMe, getPrincipals, setUser } from './api'
import Chat from './components/Chat'
import { Audit, Documents, Radar, Tools } from './components/Panels'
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
  const [error, setError] = useState('')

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

  if (error) {
    return (
      <div style={{ padding: 32, maxWidth: 620 }}>
        <h2>Could not start</h2>
        <p style={{ color: 'var(--text-dim)' }}>{error}</p>
        <p style={{ color: 'var(--text-dim)', fontSize: 13 }}>
          If the databases are missing, run <code>make data</code> and reload.
        </p>
      </div>
    )
  }

  const running = trace.length > 0 && !me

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
          {me && <Chat me={me} onTrace={setTrace} />}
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
            {tab === 'trace' && <Trace calls={trace} running={running} />}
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
