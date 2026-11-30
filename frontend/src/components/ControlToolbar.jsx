import { Play, Trash2 } from 'lucide-react'

export default function ControlToolbar({ samples, sample, loadSample, clear, autoFix, setAutoFix, running, run, issues, fixed, ready }) {
  return <div className="control-toolbar" aria-label="Workspace controls">
    <div className="nav-actions">
      <select aria-label="Sample preset" className="preset-select" value={sample} onChange={event => loadSample(event.target.value)}>
        <option value="">Load Example...</option>
        {samples.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select>
      <button className="button primary bg-gradient-to-r from-emerald-500 to-teal-500 shadow-[0_0_20px_rgba(16,185,129,0.35)] hover:from-emerald-400 hover:to-teal-400" onClick={run} disabled={running}>
        <Play size={15} />{running ? 'Running…' : 'Compile & Run'}<kbd>Ctrl ↵</kbd>
      </button>
      <button className="button" onClick={clear}><Trash2 size={14} />Clear</button>
    </div>
    <div className="nav-actions">
      <label className="switch-label">
        <input type="checkbox" role="switch" checked={autoFix} onChange={event => setAutoFix(event.target.checked)} />
        <span className="switch-track" aria-hidden="true" />AI Auto-Fix
      </label>
      <p className="issue-summary" role="status">
        {ready ? <>
          <span className={issues ? 'text-amber-800 dark:text-amber-300' : 'text-emerald-800 dark:text-emerald-300'}>{issues} {issues === 1 ? 'Issue' : 'Issues'}</span>
          <span aria-hidden="true"> • </span>
          <span className="text-emerald-800 dark:text-emerald-300">{issues ? `${fixed} Auto-Fixed` : 'Clean'}</span>
        </> : 'Awaiting analysis'}
      </p>
    </div>
  </div>
}
