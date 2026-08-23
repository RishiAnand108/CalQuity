import { useEffect, useState } from 'react'

// Placeholder shell. Chat, the tool-trace panel, confirmation cards and the
// principal switcher land on day four; this exists so the deploy can be verified
// end to end from day three.
export default function App() {
  const [health, setHealth] = useState(null)

  useEffect(() => {
    fetch('/api/health')
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth({ status: 'unreachable' }))
  }, [])

  return (
    <main style={{ fontFamily: 'system-ui, sans-serif', padding: '2rem', maxWidth: 640 }}>
      <h1>ParcelPilot Support Agent</h1>
      <p>Scaffold deployed. API status:</p>
      <pre style={{ background: '#f4f4f5', padding: '1rem', overflowX: 'auto' }}>
        {health ? JSON.stringify(health, null, 2) : 'checking…'}
      </pre>
    </main>
  )
}
