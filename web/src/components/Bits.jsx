// Small shared pieces. Kept together because each is a few lines and splitting them
// across files would cost more to navigate than it saves.

const TIER_LABEL = {
  1: 'Agreement',
  2: 'SOP',
  3: 'Policy',
  4: 'Ops guide',
  5: 'Precedent',
  6: 'Deprecated',
}

export function TierBadge({ tier }) {
  if (!tier) return null
  return (
    <span className={`badge tier-${tier}`} title={`Authority tier ${tier}`}>
      T{tier} {TIER_LABEL[tier] ?? ''}
    </span>
  )
}

// The confidence state is computed server-side from what the tools returned. It is
// never written by the model - a model asked to rate its own confidence says "high".
const CONF_TEXT = {
  grounded: 'Grounded',
  partial: 'Partial - see caveat',
  unsupported: 'Not answered',
}

export function ConfidenceBadge({ confidence }) {
  if (!confidence) return null
  return (
    <span className={`conf ${confidence}`}>
      <span className="dot" />
      {CONF_TEXT[confidence] ?? confidence}
    </span>
  )
}

// A citation chip names the clause that governed, not just the document. "According to
// the documents" is what this exists to avoid.
export function CitationChips({ citations }) {
  if (!citations?.length) return null

  const seen = new Set()
  const unique = citations.filter((c) => {
    const key = `${c.doc_id}:${c.clause_id ?? c.section ?? ''}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })

  return (
    <div className="chips">
      {unique.map((c) => (
        <span
          className="chip"
          key={`${c.doc_id}:${c.clause_id ?? c.section}`}
          title={c.text || c.title}
        >
          <TierBadge tier={c.authority_tier} />
          <strong>{c.clause_id || c.section || c.doc_id}</strong>
          <span>{c.title}</span>
        </span>
      ))}
    </div>
  )
}

export function Note({ kind = 'info', title, children }) {
  const cls = kind === 'info' ? 'note' : `note ${kind}`
  return (
    <div className={cls}>
      {title && <div className="note-title">{title}</div>}
      <div>{children}</div>
    </div>
  )
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>
}
