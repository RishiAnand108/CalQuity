import { useState } from 'react'
import { Empty, TierBadge } from './Bits.jsx'

// The trace panel is explicitly requested by the brief, so it gets real design rather
// than a JSON dump: one row per hop, the arguments the model actually passed, latency,
// and what came back. Expanding a hop shows the raw arguments, because "which tool ran
// with what" is the question a reviewer is actually asking.

function Hop({ call, index }) {
  const [open, setOpen] = useState(false)
  const failed = !call.ok

  return (
    <div className={`hop${failed ? ' err' : ''}`}>
      <div
        className="hop-head"
        onClick={() => setOpen(!open)}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && setOpen(!open)}
      >
        <span className="hop-n">{String(index + 1).padStart(2, '0')}</span>
        <span className="hop-name">{call.name}</span>
        {call.quote?.governing && <TierBadge tier={call.quote.governing.authority_tier} />}
        <span className="hop-ms">{call.latency_ms}ms</span>
      </div>

      <div className="hop-sum">{failed ? call.error : call.summary}</div>

      {open && (
        <pre className="hop-args">
          {JSON.stringify(call.args, null, 2)}
          {call.quote ? `\n\ninputs:\n${JSON.stringify(call.quote.inputs, null, 2)}` : ''}
        </pre>
      )}
    </div>
  )
}

export default function Trace({ calls, running }) {
  if (!calls.length && !running) {
    return (
      <Empty>
        No tool calls yet. Ask something and every hop the agent takes appears here.
      </Empty>
    )
  }

  return (
    <>
      {calls.map((call, i) => (
        <Hop call={call} index={i} key={`${call.name}-${i}`} />
      ))}
      {running && (
        <div className="hop">
          <div className="hop-head">
            <span className="hop-n">
              <span className="spin" />
            </span>
            <span className="hop-name">thinking…</span>
          </div>
        </div>
      )}
    </>
  )
}
