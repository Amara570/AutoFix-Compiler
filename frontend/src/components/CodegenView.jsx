import { useState } from 'react'
import { Braces, Copy } from 'lucide-react'

export default function CodegenView({ code }) {
  const [feedback, setFeedback] = useState(null)
  async function copy() {
    try { await navigator.clipboard.writeText(code); setFeedback({ code, label: 'Copied' }) }
    catch { setFeedback({ code, label: 'Copy unavailable' }) }
  }
  return <section className="panel stage-panel" aria-label="Generated Python">
    <header className="panel-heading"><h2><Braces size={16} />Generated Python</h2>
      <button className="button small" disabled={!code} onClick={copy}><Copy size={14} />{feedback && feedback.code === code ? feedback.label : 'Copy Code'}</button>
    </header>
    <div className="stage-body"><pre className="python-code">{code || 'No Python generated yet.'}</pre></div>
  </section>
}
