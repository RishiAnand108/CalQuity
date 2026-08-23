// A deliberately small renderer for the subset of Markdown the agent actually emits:
// bold, inline code, and bullet lists.
//
// Two reasons not to reach for a library. The bundle has to stay small enough to
// deploy as one serverless function, and more importantly this builds React elements
// rather than setting innerHTML - so there is no HTML-injection surface at all. Model
// output lands in the DOM as text nodes, always, whatever the model wrote.
//
// Anything it does not recognise renders as plain text, which is the right failure:
// a stray character is a cosmetic problem, a swallowed sentence is not.

// Splits on **bold** and `code`, keeping the delimiters as capture groups.
const INLINE = /(\*\*[^*]+\*\*|`[^`]+`)/g

function inline(text, keyPrefix) {
  return text.split(INLINE).map((part, i) => {
    const key = `${keyPrefix}-${i}`
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={key}>{part.slice(2, -2)}</strong>
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={key} style={{ fontFamily: 'var(--mono)', fontSize: '0.92em' }}>
          {part.slice(1, -1)}
        </code>
      )
    }
    return part
  })
}

export default function Markdown({ text }) {
  if (!text) return null

  const blocks = []
  let list = null

  const flushList = () => {
    if (!list) return
    blocks.push(
      <ul key={`ul-${blocks.length}`} style={{ margin: '8px 0', paddingLeft: 20 }}>
        {list.map((item, i) => (
          <li key={i} style={{ margin: '3px 0' }}>
            {inline(item, `li-${blocks.length}-${i}`)}
          </li>
        ))}
      </ul>,
    )
    list = null
  }

  for (const raw of text.split('\n')) {
    const line = raw.trimEnd()
    const bullet = line.match(/^\s*[-*]\s+(.*)$/)

    if (bullet) {
      list = list || []
      list.push(bullet[1])
      continue
    }

    flushList()

    if (!line.trim()) continue

    blocks.push(
      <p key={`p-${blocks.length}`} style={{ margin: '0 0 10px' }}>
        {inline(line, `p-${blocks.length}`)}
      </p>,
    )
  }
  flushList()

  return <>{blocks}</>
}
