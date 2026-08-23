import { useEffect, useRef, useState } from 'react'
import { streamChat } from '../api'
import { CitationChips, ConfidenceBadge, Note } from './Bits'
import ConfirmCard from './ConfirmCard'
import Markdown from './Markdown'

// Questions worth one click. The first four are the demo spine: the tier-1 override,
// the same question on another account, the escalation branch, and a cross-account
// attempt that the tool layer refuses.
const SAMPLES = {
  customer: [
    'What will it cost me to cancel ORD-1001?',
    'My pickup on ORD-1003 was over three hours late - am I owed a credit?',
    'What is your standard cancellation window?',
    'Show me order ORD-1002',
  ],
  support: [
    'Why is TKT-5002 breaching its SLA?',
    'What is Northstar owed for ORD-1006?',
    'Has KI-114 affected more than one account?',
  ],
  ops_admin: [
    'What is on the radar right now?',
    'Why is the Metro-East lane flagged?',
    'Which past resolutions contradict the policy?',
  ],
}

function Answer({ message }) {
  const { text, assessment, proposal, error, errorKind } = message

  return (
    <div className="msg assistant">
      <div className="msg-role">ParcelPilot agent</div>

      {text && (
        <div className="msg-body markdown">
          <Markdown text={text} />
        </div>
      )}

      {error && (
        <Note kind="bad" title={errorKind === 'no_api_key' ? 'Chat agent unavailable' : 'Error'}>
          {error}
          {errorKind === 'no_api_key' && (
            <div style={{ marginTop: 6, fontSize: 12.5 }}>
              Everything else on this page is live — the tool layer, the calculators,
              retrieval and the radar all run without a model key. Try the Tools tab.
            </div>
          )}
        </Note>
      )}

      {assessment && (
        <>
          <div style={{ marginTop: 10, display: 'flex', alignItems: 'center', gap: 10 }}>
            <ConfidenceBadge confidence={assessment.confidence} />
            {assessment.reasons?.[0] && (
              <span style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                {assessment.reasons[0]}
              </span>
            )}
          </div>

          {assessment.caveats?.map((caveat, i) => (
            <Note key={i} kind="warn" title="Caveat">
              {caveat}
            </Note>
          ))}

          {assessment.confidence === 'unsupported' && assessment.escalate_because && (
            <Note kind="bad" title="Not answered">
              {assessment.escalate_because}
            </Note>
          )}

          {assessment.ungrounded_numbers?.length > 0 && (
            <Note kind="bad" title="Grounding check failed">
              These figures traced to no source: {assessment.ungrounded_numbers.join(', ')}
            </Note>
          )}

          <CitationChips citations={assessment.citations} />
        </>
      )}

      {proposal && <ConfirmCard proposal={proposal} />}
    </div>
  )
}

export default function Chat({ me, onTrace, onBusy }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [running, setRunning] = useState(false)
  const historyRef = useRef([])
  const bottomRef = useRef(null)

  // Conversation state resets when the principal changes. Carrying it across would
  // leak one account's context into another's session.
  useEffect(() => {
    setMessages([])
    historyRef.current = []
  }, [me?.user_id])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  async function send(text) {
    const question = (text ?? input).trim()
    if (!question || running) return

    setInput('')
    setRunning(true)
    onBusy?.(true)
    onTrace([])

    setMessages((prev) => [...prev, { role: 'user', text: question }, { role: 'assistant' }])

    const calls = []
    const patch = (fields) =>
      setMessages((prev) => {
        const next = [...prev]
        next[next.length - 1] = { ...next[next.length - 1], ...fields }
        return next
      })

    try {
      await streamChat(question, historyRef.current, (event) => {
        if (event.type === 'text') patch({ text: event.text })
        else if (event.type === 'tool_call') {
          calls.push(event.call)
          onTrace([...calls])
        } else if (event.type === 'assessment') patch({ assessment: event.assessment })
        else if (event.type === 'proposal') patch({ proposal: event.proposal })
        else if (event.type === 'error') patch({ error: event.error, errorKind: event.kind })
        else if (event.type === 'done') historyRef.current = event.history || []
      })
    } catch (err) {
      patch({ error: err.message })
    } finally {
      setRunning(false)
      onBusy?.(false)
    }
  }

  const samples = SAMPLES[me?.role] || SAMPLES.customer

  return (
    <>
      <div className="messages">
        {messages.length === 0 && (
          <div className="msg">
            <div className="msg-body" style={{ color: 'var(--text-dim)' }}>
              Ask about an order, a cancellation fee, a service credit or a ticket.
              Answers come only from the document pack — when nothing in it covers the
              question, this escalates rather than guessing.
            </div>
          </div>
        )}

        {messages.map((message, i) =>
          message.role === 'user' ? (
            <div className="msg user" key={i}>
              <div className="msg-role">{me?.display_name}</div>
              <div className="msg-body">{message.text}</div>
            </div>
          ) : (
            <Answer key={i} message={message} />
          ),
        )}

        {running && (
          <div className="msg">
            <span className="spin" /> <span style={{ color: 'var(--text-dim)' }}>working…</span>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="composer">
        {messages.length === 0 && (
          <div className="samples">
            {samples.map((sample) => (
              <button key={sample} onClick={() => send(sample)} disabled={running}>
                {sample}
              </button>
            ))}
          </div>
        )}
        <div className="composer-inner">
          <textarea
            value={input}
            placeholder={`Ask as ${me?.display_name || '…'}`}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                send()
              }
            }}
            disabled={running}
          />
          <button className="primary" onClick={() => send()} disabled={running || !input.trim()}>
            Send
          </button>
        </div>
      </div>
    </>
  )
}
