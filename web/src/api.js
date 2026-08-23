// The session header stands in for a signed cookie. The client picks who it claims to
// be, and the server decides what that principal may see - which is the point: nothing
// here is trusted, and swapping the value in devtools gets you exactly the access that
// principal legitimately has, no more.
const HEADER = 'X-ParcelPilot-User'

let currentUser = null

export function setUser(userId) {
  currentUser = userId
}

function headers(extra = {}) {
  return currentUser ? { [HEADER]: currentUser, ...extra } : extra
}

async function json(path, options = {}) {
  const response = await fetch(path, { ...options, headers: headers(options.headers) })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(body.detail || `${response.status} ${response.statusText}`)
  }
  return body
}

export const getPrincipals = () => json('/api/principals')
export const getMe = () => json('/api/me')
export const getDocuments = () => json('/api/documents')
export const getSignals = () => json('/api/signals')
export const getAudit = (limit = 60) => json(`/api/audit?limit=${limit}`)
export const getEscalations = () => json('/api/escalations')
export const getTools = () => json('/api/tools')

export const runTool = (name, args = {}) =>
  json('/api/tool', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, args }),
  })

export const commitAction = (token, payload) =>
  json('/api/actions/commit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token, payload }),
  })

// Streams server-sent events. Each tool call reaches the trace panel the moment it
// runs rather than after the whole turn resolves, which is what makes a multi-hop
// answer feel like progress instead of a hang.
export async function streamChat(message, history, onEvent, signal) {
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: headers({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ message, history }),
    signal,
  })

  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail || `${response.status} ${response.statusText}`)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })

    // SSE frames are separated by a blank line. Anything after the last separator is
    // a partial frame and has to stay in the buffer.
    const frames = buffer.split('\n\n')
    buffer = frames.pop() ?? ''

    for (const frame of frames) {
      const line = frame.split('\n').find((l) => l.startsWith('data:'))
      if (!line) continue
      try {
        onEvent(JSON.parse(line.slice(5).trim()))
      } catch {
        // A frame we cannot parse is a bug worth seeing, not one worth crashing on.
        onEvent({ type: 'error', error: 'Malformed event from the server.' })
      }
    }
  }
}
