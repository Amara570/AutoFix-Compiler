import { Braces, GitFork, ListChecks, ListTree, ScanLine, Sparkles } from 'lucide-react'

const tabs = [
  ['lexer', 'Tokens', ScanLine], ['parser', 'AST', GitFork], ['semantic', 'Symbols', ListChecks],
  ['tac', 'TAC IR', ListTree], ['fix', 'AI Auto-Fix', Sparkles], ['codegen', 'Codegen & Output', Braces],
]

export default function InspectorTabs({ stage, setStage, counts }) {
  function move(event, index) {
    const target = { ArrowLeft: (index + tabs.length - 1) % tabs.length,
      ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key]
    if (target === undefined) return
    event.preventDefault()
    const id = tabs[target][0]
    setStage(id)
    event.currentTarget.parentElement.querySelector(`#inspector-tab-${id}`).focus()
  }

  return <div className="pipeline" role="tablist" aria-label="Compiler inspector">
    {tabs.map(([id, title, Icon], index) => <button key={id} id={`inspector-tab-${id}`} role="tab"
      aria-controls={`inspector-panel-${id}`} aria-selected={stage === id} tabIndex={stage === id ? 0 : -1}
      className={stage === id ? 'active' : ''} onClick={() => setStage(id)} onKeyDown={event => move(event, index)}>
      <Icon size={14} aria-hidden="true" /><span className={id === 'semantic' ? 'inspector-tab-title whitespace-nowrap' : 'inspector-tab-title'}>{title}</span>
      {id !== 'codegen' && <span className="stage-count">{counts[id] ?? 0}</span>}
    </button>)}
  </div>
}
