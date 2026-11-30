import { CircleAlert, Sparkles, Terminal } from 'lucide-react'

export function markRepairs(diagnostics, remaining) {
  const key = item => JSON.stringify([item.code, item.message])
  const counts = new Map()
  for (const issue of remaining) counts.set(key(issue), (counts.get(key(issue)) ?? 0) + 1)
  return diagnostics.map(issue => {
    const count = counts.get(key(issue)) ?? 0
    counts.set(key(issue), Math.max(0, count - 1))
    return { ...issue, repaired: count === 0 }
  })
}

function RepairButton({ onRepair }) {
  return <button className="button primary bg-gradient-to-r from-emerald-500 to-teal-500 hover:from-emerald-400 hover:to-teal-400"
    type="button" onClick={onRepair}><Sparkles size={15} aria-hidden="true" />Enable AI Auto-Fix</button>
}

export function Diagnostics({ diagnostics, selectLine, onRepair }) {
  return <section className="diagnostics-section" aria-label="Diagnostics">
      <h2 className="section-title mono flex items-center gap-2 text-xs tracking-wider text-slate-700 dark:text-slate-300"><CircleAlert size={16} />DIAGNOSTICS ({diagnostics.length})</h2>
      {onRepair && <div className="mb-3"><RepairButton onRepair={onRepair} /></div>}
      <div className="inspector-body findings">
        {!diagnostics.length && <p className="muted">No diagnostics to display.</p>}
        {diagnostics.map((issue, index) => <article key={index} className="finding">
          <div className="finding-header"><div className="finding-badges">
            <span className={`badge ${issue.severity.toLowerCase()}`}>{issue.severity}</span><code>{issue.code}</code>
            {issue.repaired && <span className="badge repaired">AUTO-FIXED</span>}
          </div><button className="line-link" onClick={() => selectLine(issue.line)}>Line {issue.line}{issue.column ? ':' + issue.column : ''}</button></div>
          <p>{issue.message}</p>
        </article>)}
      </div>
    </section>
}

export function CompilationHalt({ stage, reason, diagnostics, onOpenFix }) {
  const syntax = stage === 'Syntax Analysis'
  const tone = syntax ? 'border-rose-500/[.35] text-rose-900 dark:text-rose-200' : 'border-amber-500/[.35] text-amber-900 dark:text-amber-200'
  const blockers = diagnostics.filter(issue => issue.severity === 'ERROR' || issue.code === 'SEC001')

  return <div className="p-4">
    <section className={`rounded-xl border bg-slate-100 dark:bg-[#081014] p-4 ${tone}`} aria-labelledby="compiler-halt-title">
      <div role="status">
        <h2 id="compiler-halt-title" className="flex items-center gap-2 text-sm font-semibold">
          <CircleAlert size={16} className="shrink-0" aria-hidden="true" />Compilation Halted at {stage}
        </h2>
        <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">
          {syntax && 'Tokenization completed. Parsing failed because of a syntax error. '}{reason}
        </p>
      </div>
      {!!blockers.length && <ul className="mt-3 space-y-2 text-sm">
        {blockers.map((issue, index) => <li key={index}>
          <code className="text-xs">{issue.code} · Line {issue.line}</code>
          <p className="break-words text-slate-700 dark:text-slate-300">{issue.message}</p>
        </li>)}
      </ul>}
      <button type="button" className="button small mt-4" onClick={onOpenFix}>Open AI Auto-Fix →</button>
    </section>
  </div>
}

export function ExecutionTerminal({ execution, running, onRepair }) {
  const output = execution ? [execution.stdout, execution.stderr].filter(Boolean).join(execution.stdout.endsWith('\n') ? '' : '\n') : ''
  return <section className="panel inspector-panel" aria-label="Execution terminal"><header className="panel-heading"><h2><Terminal size={16} />Execution Terminal</h2><span className="language-chip">STDOUT</span></header>
      <div className="inspector-body terminal-shell">
        <div className={`terminal-status ${!running && execution?.exit_code === 0 ? 'exit-success' : !running && (execution?.exit_code === 1 || execution?.timed_out) ? 'exit-failure' : ''}`}>
          <span />{running ? 'Running' : execution?.timed_out ? 'Timed out' :
            execution?.exit_code != null ? `Exit ${execution.exit_code}` : execution ? 'Unavailable' : 'Waiting for execution'}
        </div>
        <div className={!running && execution?.exit_code === 1 ? 'terminal-error-banner' : undefined}>
          <pre aria-live="polite">{running ? 'Running compiler…' : output || (execution ? '(no output)' : 'Ready to execute — click Compile & Run to run the fixed code.')}</pre>
          {onRepair && <RepairButton onRepair={onRepair} />}
        </div>
      </div>
    </section>
}
