import { useId, useState } from 'react'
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

const tabs = [
  ['raw', 'TAC'],
  ['optimized', 'Optimized TAC'],
]

function TacCard({ title, rows, countLabel, optimized, highlightLine, selectLine }) {
  const [copyState, setCopyState] = useState(null)
  const copyLabel = copyState?.rows === rows ? copyState.label : 'Copy IR'

  async function copy() {
    try {
      await navigator.clipboard.writeText(rows.map(row => row.instruction).join('\n'))
      setCopyState({ rows, label: 'Copied' })
    } catch {
      setCopyState({ rows, label: 'Copy failed' })
    }
  }

  return <section className="tac-compare-card" aria-label={title} onMouseLeave={() => highlightLine(null)}>
    <header>
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <h3>{title}</h3>
        <span className="rounded-full border border-teal-400/25 px-2 py-1 font-mono text-[11px] text-slate-700 dark:text-slate-300">
          {countLabel}
        </span>
      </div>
      <button className="button small" type="button" onClick={copy} disabled={!rows.length} aria-label={`${copyLabel}: ${title}`}>
        <Copy size={13} aria-hidden="true" /><span aria-live="polite">{copyLabel}</span>
      </button>
    </header>
    {rows.length ? <ol className="tac-instructions">
      {rows.map(row => {
        const transformed = optimized && row.optimizer_changed
        return <li key={row.index} className={transformed ? 'tac-transformed' : undefined}
          onMouseEnter={() => highlightLine(row.source_line)} onMouseLeave={() => highlightLine(null)}>
          <span className="tac-index">{row.index}</span>
          <div className="tac-instruction">
            <code>{highlight(row.instruction)}</code>
            {transformed && <span className="tac-change-badge">OPTIMIZED</span>}
          </div>
          <button className="line-link" type="button" onFocus={() => highlightLine(row.source_line)}
            onBlur={() => highlightLine(null)} onClick={() => selectLine(row.source_line)}
            aria-label={`Go to source line ${row.source_line}`}>L{row.source_line}</button>
          {optimized && row.is_optimized && <span className="tac-repaired" title="Repaired source" aria-label="Repaired source">●</span>}
        </li>
      })}
    </ol> : <p className="muted">No TAC instructions to display.</p>}
  </section>
}

function OptimizationLog({ entries, selectLine }) {
  return <section className="tac-optimizer-log" aria-label="Optimization Passes Breakdown">
    <h3>Optimization Passes Breakdown</h3>
    {entries.length ? <ol>
      {entries.map((entry, index) => <li key={index}>
        <div className="tac-log-heading">
          <strong>{entry.pass_name}</strong>
          {!!entry.line_saved && <span className="tac-change-badge">−{entry.line_saved} instruction</span>}
          <button className="line-link" type="button" onClick={() => selectLine(entry.source_line)}
            aria-label={`Go to source line ${entry.source_line}`}>L{entry.source_line}</button>
        </div>
        <div className="tac-log-transform">
          <code>{entry.before}</code><span aria-label="becomes">→</span><code>{entry.after || 'Removed'}</code>
        </div>
        <p>{entry.description}</p>
      </li>)}
    </ol> : <p className="muted">No optimization rules changed this TAC.</p>}
  </section>
}

export default function TacIrView({
  instructions = [], optimizedInstructions = instructions, optimizationLog = [], stats, highlightLine, selectLine,
}) {
  const [mode, setMode] = useState('raw')
  const idPrefix = useId()
  const originalCount = stats?.original_count ?? instructions.length
  const optimizedCount = stats?.optimized_count ?? optimizedInstructions.length
  const savedCount = originalCount - optimizedCount
  const reductionPercent = stats?.reduction_percent ?? (
    originalCount ? Number((100 * savedCount / originalCount).toFixed(2)) : 0
  )

  function handleTabKey(event, index) {
    const next = { ArrowLeft: 1 - index, ArrowRight: 1 - index, Home: 0, End: tabs.length - 1 }[event.key]
    if (next === undefined) return
    event.preventDefault()
    setMode(tabs[next][0])
    event.currentTarget.parentElement.children[next].focus()
  }

  return <section className="panel inspector-panel" aria-label="Three-address code">
    <header className="panel-heading">
      <h2>TAC IR Optimizer</h2>
      <span className="tac-metrics ml-auto">{savedCount} lines saved ({reductionPercent}%)</span>
    </header>
    <div className="inspector-body tac-optimizer-body">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-teal-400/25 bg-slate-100 dark:bg-[#081014] px-3 py-2 text-xs text-slate-700 dark:text-slate-200">
        <span>Before Optimization: <strong>{originalCount} lines</strong></span>
        <span className="text-teal-800 dark:text-teal-300" aria-hidden="true">→</span>
        <span>After Optimization: <strong>{optimizedCount} lines</strong></span>
      </div>
      <div className="flex w-fit gap-1 rounded-lg border border-teal-400/25 bg-slate-100 dark:bg-[#081014] p-1"
        role="tablist" aria-label="TAC view">
        {tabs.map(([id, label], index) => <button type="button" key={id} role="tab" id={`${idPrefix}-tab-${id}`}
          aria-selected={mode === id} aria-controls={`${idPrefix}-panel-${id}`} tabIndex={mode === id ? 0 : -1}
          className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${mode === id
            ? 'bg-emerald-500/[.15] text-teal-800 dark:text-teal-200 ring-1 ring-inset ring-emerald-500/40'
            : 'text-slate-700 dark:text-slate-300 hover:text-teal-800 dark:hover:text-teal-200'}`}
          onClick={() => setMode(id)} onKeyDown={event => handleTabKey(event, index)}>{label}</button>)}
      </div>
      <div id={`${idPrefix}-panel-raw`} role="tabpanel" aria-labelledby={`${idPrefix}-tab-raw`}
        hidden={mode !== 'raw'} tabIndex={0} className="min-w-0">
        <TacCard title="Unoptimized TAC IR" rows={instructions} countLabel={`Total: ${originalCount} lines`}
          highlightLine={highlightLine} selectLine={selectLine} />
      </div>
      <div id={`${idPrefix}-panel-optimized`} role="tabpanel" aria-labelledby={`${idPrefix}-tab-optimized`}
        hidden={mode !== 'optimized'} tabIndex={0} className="min-w-0 space-y-3">
        <TacCard title="Optimized TAC IR" rows={optimizedInstructions} optimized
          countLabel={`Total: ${optimizedCount} lines (Reduced from ${originalCount})`}
          highlightLine={highlightLine} selectLine={selectLine} />
        <OptimizationLog entries={optimizationLog} selectLine={selectLine} />
      </div>
    </div>
  </section>
}
