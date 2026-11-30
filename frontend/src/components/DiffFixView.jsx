import { Check, CheckCircle2, Code2, Sparkles } from 'lucide-react'
import { Diagnostics } from './RightInspector.jsx'

function SourcePanel({ title, variant, source, counterpart, errorLines = [] }) {
  const otherLines = new Map()
  for (const line of (counterpart ?? '').split('\n')) {
    otherLines.set(line, (otherLines.get(line) ?? 0) + 1)
  }
  const highlightedLines = new Set(errorLines)
  const highlight = variant === 'original' ? 'bg-rose-500/10 text-rose-800 dark:text-rose-300' : 'bg-emerald-500/10 text-emerald-800 dark:text-emerald-300'
  return <article className={`source-block ${variant}`}>
    <h3>{title}</h3>
    <pre>{source == null ? 'No source available.' : source.split('\n').map((line, index) => {
      const matches = otherLines.get(line) ?? 0
      if (matches) otherLines.set(line, matches - 1)
      const changed = !matches || highlightedLines.has(index + 1)
      return <span key={index} className={`block min-h-[1.75em] ${changed ? highlight : ''}`}>{line}</span>
    })}</pre>
  </article>
}

export default function DiffFixView({ sourceCode, analyzed, lastBuggySession, repairs, applied, canApply, onApplyFix, diagnostics, selectLine }) {
  const empty = !sourceCode?.trim()
  const original = lastBuggySession?.originalCode ?? sourceCode
  const fixed = lastBuggySession?.fixedCode
  const findings = lastBuggySession?.diagnostics ?? diagnostics
  const hasComparison = !empty && (findings.length > 0 || repairs > 0 || lastBuggySession !== null)
  const buttonStyle = canApply
    ? 'primary bg-gradient-to-r from-emerald-500 to-teal-500 hover:from-emerald-400 hover:to-teal-400 text-slate-950 font-semibold shadow-[0_0_20px_rgba(16,185,129,0.3)]'
    : 'apply-fix-disabled bg-slate-100 dark:bg-slate-800/70 text-slate-500 cursor-not-allowed'

  return <section className="panel stage-panel" aria-label="Auto-fix comparison">
    <header className="panel-heading"><h2><Sparkles size={16} />AI Auto-Fix</h2>
      {hasComparison && (applied ? <span className="badge repaired">✓ Applied to Editor</span> :
        <button type="button" className={`button small ${buttonStyle}`} disabled={!canApply} onClick={onApplyFix}>
        <Check size={14} aria-hidden="true" />Apply Fix to Editor
      </button>)}
    </header>
    {empty ? <div className="stage-body grid place-items-center">
      <div role="status" className="w-full max-w-md rounded-xl border border-slate-300 dark:border-slate-700/80 bg-slate-100 dark:bg-[#081014] p-6 text-center">
        <span className="mb-4 inline-flex rounded-full border border-slate-300 dark:border-slate-700/80 bg-slate-100 dark:bg-slate-800/70 p-3 text-slate-600 dark:text-slate-400">
          <Code2 size={28} aria-hidden="true" />
        </span>
        <h3 className="text-lg font-semibold text-slate-700 dark:text-slate-200">No Code to Analyze</h3>
        <p className="muted mx-auto mt-2 max-w-xs">Paste Python or AutoFix code into the Source Editor, or select a sample preset above to inspect diagnostics and AI repairs.</p>
      </div>
    </div> : hasComparison ? <>
      <p className="repair-summary"><span className="badge repaired">{repairs} {repairs === 1 ? 'repair' : 'repairs'} {applied ? 'applied' : 'suggested'}</span></p>
      <div className="stage-body">
        <div className="diff-grid">
          <SourcePanel title="Original Source" variant="original" source={original} counterpart={fixed}
            errorLines={findings.map(issue => issue.line)} />
          <SourcePanel title="Auto-Fixed Source" variant="repaired" source={fixed} counterpart={original} />
        </div>
        <Diagnostics diagnostics={applied ? findings.map(issue => ({ ...issue, repaired: true })) : findings}
          selectLine={selectLine} />
      </div>
    </> : !analyzed ? <p className="stage-body muted" role="status">Awaiting analysis</p> :
      <div className="stage-body grid place-items-center">
        <div role="status" className="w-full max-w-md rounded-xl border border-emerald-500/25 bg-gradient-to-br from-emerald-50 dark:from-emerald-950/40 to-white dark:to-[#081014]/90 p-6 text-center shadow-[0_0_32px_rgba(16,185,129,0.10)] backdrop-blur">
          <span className="mb-4 inline-flex rounded-full border border-emerald-500/40 bg-emerald-500/[.15] p-3 text-emerald-800 dark:text-emerald-400 shadow-[0_0_22px_rgba(16,185,129,0.25)]">
            <CheckCircle2 size={28} aria-hidden="true" />
          </span>
          <h3 className="text-lg font-semibold text-emerald-800 dark:text-emerald-300">Error-Free Code</h3>
          <p className="muted mx-auto mt-2 max-w-xs">No syntax, semantic, or security issues were detected. Your source code is clean and ready for execution.</p>
          <span className="mt-5 inline-flex rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-semibold text-emerald-800 dark:text-emerald-300">
            ✓ Verified Clean • 0 Issues Found
          </span>
        </div>
      </div>}
  </section>
}
