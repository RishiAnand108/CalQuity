import { useEffect, useState } from 'react'
import { getAudit, getDocuments, getSignals, getTools, runTool } from '../api'
import { Empty, Note, TierBadge } from './Bits'

function useEndpoint(fetcher, deps) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let live = true
    setLoading(true)
    setError('')
    fetcher()
      .then((body) => live && setData(body))
      .catch((err) => live && setError(err.message))
      .finally(() => live && setLoading(false))
    return () => {
      live = false
    }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps

  return { data, error, loading }
}

function Loading() {
  return (
    <div className="empty">
      <span className="spin" />
    </div>
  )
}

// --- ops radar ----------------------------------------------------------------------

export function Radar({ me }) {
  const { data, error, loading } = useEndpoint(getSignals, [me?.user_id])

  if (loading) return <Loading />
  if (error) {
    return (
      <Note kind="warn" title="Not available">
        {error}
        <div style={{ marginTop: 6, fontSize: 12.5 }}>
          The radar is gated on the <code>scan_signals</code> capability, which only the
          ops admin holds. Switch to <strong>Ops Desk</strong> in the header.
        </div>
      </Note>
    )
  }

  const signals = data?.signals || []
  if (!signals.length) return <Empty>No signals.</Empty>

  return (
    <>
      <Note kind="info" title="Detection is deterministic">
        Every count, ratio and threshold below is computed in Python from the workbook,
        ranked by severity × accounts affected × recency. No model decided any of it.
      </Note>

      {signals.map((signal, i) => (
        <div className="card" key={i}>
          <div className="card-title">
            <span className={`badge sev-${signal.severity}`}>{signal.severity}</span>
            <span style={{ flex: 1 }}>{signal.title}</span>
            <span style={{ fontSize: 11, color: 'var(--text-faint)', fontWeight: 400 }}>
              rank {signal.rank}
            </span>
          </div>
          <div className="card-sub">{signal.detail}</div>

          <div style={{ marginTop: 8, fontSize: 11.5, color: 'var(--text-faint)' }}>
            <span className="badge" style={{ color: 'var(--text-faint)' }}>
              {signal.detector}
            </span>{' '}
            {signal.accounts?.length > 0 && <>· {signal.accounts.join(', ')} </>}
            {signal.tickets?.length > 0 && <>· {signal.tickets.slice(0, 5).join(', ')}</>}
            {signal.orders?.length > 0 && <>· {signal.orders.slice(0, 5).join(', ')}</>}
          </div>
        </div>
      ))}
    </>
  )
}

// --- audit log ----------------------------------------------------------------------

const EFFECT_COLOUR = {
  allow: 'var(--ok)',
  deny: 'var(--bad)',
  not_found: 'var(--warn)',
  error: 'var(--bad)',
}

export function Audit({ me }) {
  const { data, error, loading } = useEndpoint(() => getAudit(80), [me?.user_id])

  if (loading) return <Loading />
  if (error) {
    return (
      <Note kind="warn" title="Internal only">
        {error}
        <div style={{ marginTop: 6, fontSize: 12.5 }}>
          Switch to a ParcelPilot agent in the header to read the log.
        </div>
      </Note>
    )
  }

  const entries = data?.entries || []

  return (
    <>
      <Note kind="info" title={`Every gate decision, ${data?.backend} backend`}>
        Denials are recorded with the principal, the tool and the arguments. This is what
        makes “enforced in the data layer” checkable rather than something to take on
        trust.
      </Note>

      {entries.length === 0 ? (
        <Empty>Nothing logged yet. Try a cross-account lookup.</Empty>
      ) : (
        <div className="tbl-wrap">
          <table>
            <thead>
              <tr>
                <th>Effect</th>
                <th>Who</th>
                <th>Tool</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td className="mono" style={{ color: EFFECT_COLOUR[entry.effect] }}>
                    {entry.effect}
                  </td>
                  <td className="mono">{entry.principal}</td>
                  <td className="mono">{entry.tool}</td>
                  <td style={{ color: 'var(--text-dim)' }}>{entry.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

// --- the authority ladder -----------------------------------------------------------

export function Documents({ me }) {
  const { data, error, loading } = useEndpoint(getDocuments, [me?.user_id])

  if (loading) return <Loading />
  if (error) return <Note kind="bad">{error}</Note>

  return (
    <>
      <Note kind="info" title="What this principal can see">
        Filtered by visibility, so a customer does not learn that another account’s
        agreement exists by reading this list.
      </Note>

      {(data?.documents || []).map((doc) => (
        <div className="card" key={doc.doc_id}>
          <div className="card-title">
            <TierBadge tier={doc.authority_tier} />
            <span style={{ flex: 1 }}>{doc.title}</span>
            {doc.status === 'DEPRECATED' && (
              <span className="badge tier-6">deprecated</span>
            )}
          </div>
          <div className="card-sub">
            {doc.governs}
            <div style={{ marginTop: 5, fontSize: 11.5, color: 'var(--text-faint)' }}>
              {doc.version} · effective {doc.effective_from} · {doc.visibility}
              {doc.superseded_by && <> · superseded by {doc.superseded_by}</>}
              {!doc.is_binding && <> · not an entitlement source</>}
            </div>
          </div>
        </div>
      ))}
    </>
  )
}

// --- tool catalogue, callable ---------------------------------------------------------

export function Tools({ me }) {
  const { data, error, loading } = useEndpoint(getTools, [me?.user_id])
  const [selected, setSelected] = useState(null)
  const [args, setArgs] = useState('{}')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)

  // Validate as the user types rather than on submit. A JSON typo is the most likely
  // thing to go wrong here, and finding out after a round trip is a worse experience
  // than being told immediately.
  let argsError = ''
  try {
    const parsed = JSON.parse(args || '{}')
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      argsError = 'Arguments must be a JSON object, e.g. {"order_id": "ORD-1001"}'
    }
  } catch (err) {
    argsError = err.message
  }

  useEffect(() => {
    setResult(null)
    setSelected(null)
  }, [me?.user_id])

  if (loading) return <Loading />
  if (error) return <Note kind="bad">{error}</Note>

  const tools = data?.tools || []
  const leaks = tools.filter((t) => 'account_id' in (t.input_schema?.properties || {}))

  async function invoke() {
    setBusy(true)
    try {
      setResult(await runTool(selected, JSON.parse(args || '{}')))
    } catch (err) {
      setResult({ ok: false, error: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Note kind={leaks.length ? 'warn' : 'info'} title="Schemas this principal's model receives">
        {me?.is_staff ? (
          <>
            Staff tools expose <code>account_id</code> on {leaks.length} tools, because
            staff scope is every account.
          </>
        ) : (
          <>
            <strong>No tool exposes an account_id.</strong> The model cannot express a
            cross-account request — the function signature has nowhere to put one.
          </>
        )}
      </Note>

      {tools.map((tool) => {
        const props = Object.keys(tool.input_schema?.properties || {})
        const active = selected === tool.name
        return (
          <div className="card" key={tool.name}>
            <div className="card-title">
              <span className="hop-name" style={{ flex: 1 }}>
                {tool.name}
              </span>
              <button
                onClick={() => {
                  setSelected(active ? null : tool.name)
                  setResult(null)
                  setArgs('{}')
                }}
              >
                {active ? 'Close' : 'Run'}
              </button>
            </div>
            <div className="card-sub">{tool.description}</div>
            <div style={{ marginTop: 6, fontSize: 11.5, color: 'var(--text-faint)' }}>
              args: {props.length ? props.join(', ') : 'none — scope comes from the session'}
            </div>

            {active && (
              <>
                <textarea
                  aria-label={`Arguments for ${tool.name}, as JSON`}
                  value={args}
                  onChange={(e) => setArgs(e.target.value)}
                  spellCheck={false}
                  style={{
                    width: '100%',
                    marginTop: 10,
                    fontFamily: 'var(--mono)',
                    fontSize: 12,
                    padding: 8,
                    borderRadius: 6,
                    border: '1px solid var(--border-strong)',
                    background: 'var(--bg)',
                    color: 'var(--text)',
                    minHeight: 60,
                  }}
                />
                {argsError && (
                  <div style={{ color: 'var(--bad)', fontSize: 12, marginTop: 6 }}>
                    {argsError}
                  </div>
                )}
                <div className="card-actions">
                  <button
                    className="primary"
                    onClick={invoke}
                    disabled={busy || Boolean(argsError)}
                  >
                    {busy ? 'Running…' : 'Invoke'}
                  </button>
                  {result && <button onClick={() => setResult(null)}>Clear</button>}
                </div>
                {result && (
                  <pre className="hop-args" style={{ marginTop: 10, maxHeight: 320 }}>
                    {JSON.stringify(result, null, 2)}
                  </pre>
                )}
              </>
            )}
          </div>
        )
      })}
    </>
  )
}
