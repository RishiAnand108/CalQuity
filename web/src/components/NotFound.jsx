// Shown for any path the app does not route. A single-page app that silently renders
// its home screen on a typo leaves the reader wondering whether they mistyped or
// whether the link is dead - saying so is cheap and removes the doubt.
export default function NotFound({ path, onHome }) {
  return (
    <div style={{ padding: '48px 32px', maxWidth: 560, margin: '0 auto' }}>
      <div style={{ fontFamily: 'var(--mono)', fontSize: 12, color: 'var(--text-faint)' }}>
        404
      </div>
      <h2 style={{ margin: '6px 0 10px', fontSize: 22 }}>No such page</h2>
      <p style={{ color: 'var(--text-dim)', marginTop: 0 }}>
        Nothing is routed at <code>{path}</code>. This app has a single screen — the
        panels on the right are tabs within it, not separate URLs.
      </p>
      <div style={{ marginTop: 18 }}>
        <button className="primary" onClick={onHome}>
          Go to the agent
        </button>
      </div>
      <p style={{ color: 'var(--text-faint)', fontSize: 12.5, marginTop: 22 }}>
        Looking for the API? <code>/api/health</code>, <code>/api/documents</code>,{' '}
        <code>/api/tools</code>.
      </p>
    </div>
  )
}
