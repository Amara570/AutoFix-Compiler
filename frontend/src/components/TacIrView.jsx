import { useState } from 'react'
import { Copy } from 'lucide-react'

function highlight(text) {
  const tokens = text.split(/("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|(?<![\p{L}\p{N}_])(?:t\d+|L\d+|PARAM|CALL|GOTO|IF_FALSE|LABEL)(?![\p{L}\p{N}_])|==|!=|<=|>=|[+*/=<>-])/u)
  return tokens.map((token, index) => {
    if (index % 2 === 0) return token
    const kind = /^['"]/.test(token) ? 'literal' : /^t\d+$/.test(token) ? 'temp' :
      /^L\d+$/.test(token) ? 'label' : 'operator'
    return <span key={index} className={`tac-${kind}`}>{token}</span>
  })
}

export default function TacIrView({ instructions = [], optimized, highlightLine, selectLine }) {
  const [copyState, setCopyState] = useState(null)
  const copyLabel = copyState?.instructions === instructions ? copyState.label : 'Copy IR'

  async function copy() {
    try {
      await navigator.clipboard.writeText(instructions.map(row => row.instruction).join('\n'))
      setCopyState({ instructions, label: 'Copied' })
    } catch {
      setCopyState({ instructions, label: 'Copy failed' })
    }
  }

  return <section className="panel inspector-panel" aria-label="Three-address code">
    <header className="panel-heading">
      <h2 className="mono"># THREE-ADDRESS CODE <span className="muted">({instructions.length} instructions)</span></h2>
      <div className="tac-actions">
        <button className="button" type="button" onClick={copy} disabled={!instructions.length}>
          <Copy size={14} aria-hidden="true" /><span aria-live="polite">{copyLabel}</span>
        </button>
        <span className={`badge tac-mode ${optimized ? 'repaired' : 'language-chip'}`}>
          {optimized ? 'Optimized IR' : 'Raw IR'}
        </span>
      </div>
    </header>
    <div className="inspector-body tac-body" onMouseLeave={() => highlightLine(null)}>
      {instructions.length ? <table className="tac-table mono">
        <thead><tr><th scope="col">#</th><th scope="col">Op</th><th scope="col">TAC Instruction</th><th scope="col">Src Line</th></tr></thead>
        <tbody>{instructions.map(row => <tr key={row.index}
          onMouseEnter={() => highlightLine(row.source_line)} onMouseLeave={() => highlightLine(null)}>
          <td>{row.index}</td>
          <td><span className={`badge tac-op tac-op-${row.op.toLowerCase()}`}>{row.op}</span></td>
          <td><code>{highlight(row.instruction)}</code></td>
          <td><button className="line-link" type="button"
            onFocus={() => highlightLine(row.source_line)} onBlur={() => highlightLine(null)}
            onClick={() => selectLine(row.source_line)} aria-label={`Go to source line ${row.source_line}`}>
            L{row.source_line}
          </button>{row.is_optimized && <span className="tac-repaired" title="Repaired source" aria-label="Repaired source">●</span>}</td>
        </tr>)}</tbody>
      </table> : <p className="muted">No TAC instructions to display.</p>}
    </div>
  </section>
}
