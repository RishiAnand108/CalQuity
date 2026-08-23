import { useState } from 'react'
import { commitAction } from '../api'
import { Note } from './Bits'

// The confirm button is the only thing that can redeem a proposal token. The model
// drafts; nothing is written until a person clicks here. That is structural rather
// than a prompt instruction - there is no tool that commits directly.
export default function ConfirmCard({ proposal }) {
  const [state, setState] = useState('pending')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')

  async function confirm() {
    setState('working')
    try {
      setResult(await commitAction(proposal.token, proposal.payload))
      setState('committed')
    } catch (err) {
      setError(err.message)
      setState('failed')
    }
  }

  if (state === 'committed') {
    return (
      <Note kind="info" title="Done">
        {result?.reference ? (
          <>
            Reference <strong>{result.reference}</strong>. A support agent will pick this up.
          </>
        ) : (
          <>
            {result?.field} on {result?.ticket_id} is now <strong>{result?.value}</strong>.
          </>
        )}
      </Note>
    )
  }

  if (state === 'declined') {
    return (
      <Note kind="warn" title="Not sent">
        Nothing was written. The draft is discarded.
      </Note>
    )
  }

  return (
    <div className="card" style={{ marginTop: 12, borderColor: 'var(--accent)' }}>
      <div className="card-title">
        {proposal.label}
        <span className="badge" style={{ color: 'var(--text-faint)' }}>
          needs your confirmation
        </span>
      </div>

      <div className="card-sub">
        {proposal.summary_lines?.map((line, i) => (
          <div key={i}>{line}</div>
        ))}
      </div>

      {state === 'failed' && (
        <Note kind="bad" title="Rejected">
          {error}
        </Note>
      )}

      <div className="card-actions">
        <button className="primary" onClick={confirm} disabled={state === 'working'}>
          {state === 'working' ? 'Sending…' : 'Confirm'}
        </button>
        <button onClick={() => setState('declined')} disabled={state === 'working'}>
          Cancel
        </button>
      </div>
    </div>
  )
}
