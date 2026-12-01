import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { BookOpen, Braces, ChevronDown, CirclePlay, GitFork, Library, Maximize2, Minimize2,
  Network, PanelLeftClose, PanelLeftOpen, Sigma, Sparkles, Table, Terminal, Workflow } from 'lucide-react'
import LandingPage from './components/LandingPage.jsx'
import TopNav from './components/TopNav.jsx'
import ControlToolbar from './components/ControlToolbar.jsx'
import TokensView from './components/TokensView.jsx'
import SymbolsView from './components/SymbolsView.jsx'
import DiffFixView from './components/DiffFixView.jsx'
import CodegenView from './components/CodegenView.jsx'
import TacIrView from './components/TacIrView.jsx'
import { CompilationHalt, ExecutionTerminal, markRepairs } from './components/RightInspector.jsx'
import useCompiler from './useCompiler.js'

const CodeEditorPane = lazy(() => import('./components/CodeEditorPane.jsx'))
const AstGraphCanvas = lazy(() => import('./components/AstGraphCanvas.jsx'))
const ParsingLabView = lazy(() => import('./components/ParsingLabView.jsx'))
const syntaxDependentStages = ['parser', 'semantic', 'tac', 'codegen']
const semanticDependentStages = ['tac', 'codegen']
const grammarStages = [
  ['cfg', 'CFG Explorer', BookOpen],
  ['sets', 'FIRST & FOLLOW', Sigma],
  ['table', 'LL(1) Parsing Table', Table],
  ['predictive', 'Predictive Parser', CirclePlay],
  ['parse-tree', 'Parse Tree Explorer', Network],
]
const sidebarSections = [
  ['analysis', 'Compiler Analysis', [
    ['lexer', 'Token Explorer', Braces],
    ['parser', 'AST Explorer', GitFork],
    ['tac', 'Compiler Pipeline', Workflow],
    ['semantic', 'Symbol Table', Library],
  ]],
  ['grammar', 'Grammar & Parsing', grammarStages],
  ['output', 'Auto-Fix & Codegen', [
    ['fix', 'AI Auto-Fix', Sparkles],
    ['codegen', 'Codegen & Output', Terminal],
  ]],
]
const phaseTitles = Object.fromEntries(sidebarSections.flatMap(([, title, items]) =>
  items.map(([id, label]) => [id, [title, label]])))

function PhaseSidebar({ stage, collapsed, onCollapse, onNavigate, inert, issues }) {
  const [closedSections, setClosedSections] = useState({})
  const CollapseIcon = collapsed ? PanelLeftOpen : PanelLeftClose
  const collapseLabel = collapsed ? 'Expand compiler phases' : 'Collapse compiler phases'

  function stageLink(id, label, Icon) {
    return <button key={id} type="button" className="phase-link"
      aria-current={stage === id ? 'page' : undefined} onClick={() => onNavigate(id)}>
      <Icon size={17} strokeWidth={1.75} aria-hidden="true" /><span>{label}</span>
      {id === 'fix' && issues > 0 && <small className="phase-issue-badge" aria-label={`${issues} ${issues === 1 ? 'issue' : 'issues'}`}>{issues}</small>}
    </button>
  }

  return <nav className="phase-sidebar" aria-label="Compiler phases" inert={inert}>
    <header className="phase-sidebar-header">
      {!collapsed && <h2>Compiler Phases</h2>}
      <button type="button" className="phase-collapse" aria-expanded={!collapsed} aria-controls="compiler-phase-links"
        aria-label={collapseLabel} title={collapseLabel} onClick={onCollapse}>
        <CollapseIcon size={17} aria-hidden="true" />
      </button>
    </header>
    <div id="compiler-phase-links" className="phase-links" hidden={collapsed}>
      {sidebarSections.map(([id, title, items]) => <div className="phase-section" key={id}>
        <h3>
          <button type="button" className="phase-disclosure" aria-expanded={!closedSections[id]}
            aria-controls={`phase-section-${id}`} onClick={() =>
              setClosedSections(previous => ({ ...previous, [id]: !previous[id] }))}>
            {title}<ChevronDown size={14} aria-hidden="true" />
          </button>
        </h3>
        <div id={`phase-section-${id}`} className="phase-section-items" hidden={closedSections[id]}>
          {items.map(([itemId, label, Icon]) => stageLink(itemId, label, Icon))}
        </div>
      </div>)}
    </div>
  </nav>
}

function buggySnapshot(result) {
  if (!result || result.diagnostics.some(issue => issue.code === 'API001')) return null
  if (!result.diagnostics.length && !result.suggested_repairs_count) return null
  return {
    originalCode: result.original_source,
    fixedCode: result.suggested_fixed_source ?? result.original_source,
    diagnostics: markRepairs(result.diagnostics, result.remaining_diagnostics),
  }
}

function isApplied(session, source) {
  return Boolean(session && session.originalCode !== session.fixedCode && source === session.fixedCode)
}

function statementAt(statements, line, column) {
  const onLine = statements.filter(item => item.line <= line && item.end_line >= line)
  return onLine.find(item => (item.line < line || item.column <= column)
    && (item.end_line > line || item.end_column > column)) ?? onLine[0]
}

export default function App() {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light')

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'light' ? '#F8FAFC' : '#050B0E')
    try {
      localStorage.setItem('autofix-theme', theme)
    } catch {
      // The toggle still works for the current session.
    }
  }, [theme])

  const [showStudio, setShowStudio] = useState(false)
  const [code, setCode] = useState(null)
  const sourceRef = useRef(null)
  const requestedSample = useRef(null)
  const [sample, setSample] = useState('')
  const [samples, setSamples] = useState([])
  const [sampleError, setSampleError] = useState(false)
  const [autoFix, setAutoFix] = useState(false)
  const [stage, setStage] = useState('parser')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [inspectorExpanded, setInspectorExpanded] = useState(false)
  const inspectorRef = useRef(null)
  const inspectorContentRef = useRef(null)
  const expandButtonRef = useRef(null)
  const phaseHeadingRef = useRef(null)
  const [selection, setSelection] = useState(null)
  const [parserSelection, setParserSelection] = useState(null)
  const [parserMode, setParserMode] = useState('ll1')
  const [lastBuggySession, setLastBuggySession] = useState(null)
  const compiler = useCompiler(code, autoFix, showStudio, sourceRef)
  const { current, status, running, run, analyze, reset } = compiler
  const result = current ? compiler.result : null
  const inParsingLab = grammarStages.some(([id]) => id === stage)
  const statements = result?.parsing_lab?.statements
  const activeStatement = statements?.find(item => item.id === parserSelection?.id)
    ?? (statements && parserSelection && statementAt(statements, parserSelection.line, parserSelection.column))
    ?? statements?.[0]
  const applied = isApplied(lastBuggySession, code)
  const comparison = applied ? lastBuggySession : buggySnapshot(result) ??
    (!result && code === lastBuggySession?.originalCode ? lastBuggySession : null)
  const runAndShow = useCallback(() => {
    setStage('codegen')
    run()
  }, [run])
  function changeAutoFix(enabled) {
    if (enabled === autoFix) return
    reset()
    setAutoFix(enabled)
  }

  useEffect(() => {
    if (!result || result.diagnostics.some(issue => issue.code === 'API001')) return
    const snapshot = buggySnapshot(result)
    setLastBuggySession(previous => isApplied(previous, result.original_source) ? previous : snapshot)
  }, [result])

  useEffect(() => {
    const controller = new AbortController()
    fetch((import.meta.env.VITE_API_URL || "").replace(/\/$/, "") + "/api/samples", { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error('Could not load presets')
        return response.json()
      })
      .then(items => {
        setSamples(items)
        const initial = items.find(item => item.id === (requestedSample.current ?? 'all_bugs')) ?? items[0]
        if (initial && sourceRef.current === null) {
          sourceRef.current = initial.code
          setSample(initial.id)
          setCode(initial.code)
        }
      })
      .catch(error => { if (error.name !== 'AbortError') setSampleError(true) })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!showStudio) return
    function onKey(event) {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !event.defaultPrevented) {
        event.preventDefault()
        runAndShow()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [runAndShow, showStudio])

  useEffect(() => {
    if (!showStudio || !inspectorExpanded) return
    function exitOnEscape(event) {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      event.preventDefault()
      setInspectorExpanded(false)
      expandButtonRef.current?.focus({ preventScroll: true })
    }
    window.addEventListener('keydown', exitOnEscape)
    return () => window.removeEventListener('keydown', exitOnEscape)
  }, [showStudio, inspectorExpanded])

  useLayoutEffect(() => {
    if (inspectorContentRef.current) inspectorContentRef.current.scrollTop = 0
  }, [stage])

  function navigateStage(next) {
    setSelection(null)
    setStage(next)
  }

  function navigateFromSidebar(next) {
    navigateStage(next)
    if (window.matchMedia('(max-width: 767px)').matches) inspectorRef.current?.scrollIntoView({ block: 'start' })
  }

  function updateSource(value, resetAutoFix = false) {
    if (resetAutoFix) changeAutoFix(false)
    if (sourceRef.current === value) return
    reset()
    sourceRef.current = value
    setSelection(null)
    setParserSelection(null)
    setCode(value)
  }

  function loadSample(id) {
    const item = samples.find(candidate => candidate.id === id)
    if (!id || item) {
      setSample(id)
      changeAutoFix(false)
      if (item) {
        setLastBuggySession(null)
        updateSource(item.code)
      }
    }
  }

  function clear() {
    setSample('')
    changeAutoFix(false)
    setLastBuggySession(null)
    updateSource('')
  }

  function selectLine(line) {
    if (current) setSelection({ line, focus: true })
  }

  function highlightLine(line) {
    if (current) setSelection(line ? { line, focus: false } : null)
  }

  function selectToken(token) {
    if (current) setSelection({ ...token.editor_range, focus: true })
  }

  function highlightToken(token) {
    if (!current) return
    setSelection(previous => token ? { ...token.editor_range, focus: false } : previous?.focus ? previous : null)
  }

  function chooseStatement(id) {
    setParserSelection({ id })
  }

  function chooseEditorLine(line, column) {
    if (!statements) {
      setParserSelection({ line, column })
      return
    }
    const item = statementAt(statements, line, column)
    if (item) chooseStatement(item.id)
  }

  const diagnostics = markRepairs(result?.diagnostics ?? [], result?.remaining_diagnostics ?? [])
  const suggestedSource = result?.suggested_fixed_source
  const suggestedRepairs = result?.suggested_repairs_count ?? 0
  const canApply = current && !running && suggestedRepairs > 0 && suggestedSource !== result.original_source
  const repairedCount = diagnostics.filter(issue => issue.repaired).length
  const remaining = result?.remaining_diagnostics ?? []
  const haltedStage = result?.halted_stage
  const blockedStages = haltedStage === 'Syntax Analysis' ? syntaxDependentStages
    : haltedStage === 'Semantic Analysis' ? semanticDependentStages : []
  const canRepair = !autoFix && !running && remaining.some(issue =>
    issue.code !== 'API001' && (issue.severity === 'ERROR' || issue.code === 'SEC001'))

  if (!showStudio) return <LandingPage open={(selected, sampleId) => {
    if (selected) setStage(selected)
    if (sampleId) {
      requestedSample.current = sampleId
      if (samples.length) loadSample(sampleId)
    }
    setShowStudio(true)
  }} />

  const ExpandIcon = inspectorExpanded ? Minimize2 : Maximize2
  const [phaseGroup, phaseTitle] = phaseTitles[stage]
  const activeTitle = stage === 'table' && parserMode === 'lr1' ? 'LR(1) Parsing Table' : phaseTitle
  return <div className="studio studio-enter" data-inspector-expanded={inspectorExpanded}>
    <div className="studio-chrome" inert={inspectorExpanded}>
      <TopNav home={() => setShowStudio(false)} theme={theme}
        toggleTheme={() => setTheme(previous => previous === 'light' ? 'dark' : 'light')} />
      <ControlToolbar {...{ samples, sample, loadSample, clear, autoFix, running }} setAutoFix={changeAutoFix}
        run={runAndShow} issues={diagnostics.length} fixed={repairedCount} ready={Boolean(result)} />
    </div>
    <main className={`studio-workspace${sidebarCollapsed ? ' phase-sidebar-collapsed' : ''}`}>
      <PhaseSidebar stage={stage} collapsed={sidebarCollapsed} inert={inspectorExpanded} issues={diagnostics.length}
        onCollapse={() => setSidebarCollapsed(!sidebarCollapsed)} onNavigate={navigateFromSidebar} />
      <div className="workspace-source" inert={inspectorExpanded}>
        <Suspense fallback={<section className="panel empty-state" role="status">Loading source editor…</section>}>
          <CodeEditorPane theme={theme === 'light' ? 'vs' : 'vs-dark'} code={code} setCode={updateSource} onPaste={() => changeAutoFix(false)}
            onEditorLine={chooseEditorLine}
            language={result?.language}
            diagnostics={current ? diagnostics : []}
            selection={selection} run={runAndShow} status={sampleError && code == null ? 'Presets unavailable' : status} />
        </Suspense>
      </div>
      <div className="workspace-inspector-slot">
      <section id="workspace-inspector" className={`workspace-inspector${inspectorExpanded ? ' is-expanded' : ''}`}
        aria-label="Compiler inspector" ref={inspectorRef}>
        <header className="inspector-toolbar flex h-11 shrink-0 items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800/80 bg-slate-100 dark:bg-[#070E12] px-4">
          <h2 id="active-phase-heading" ref={phaseHeadingRef} tabIndex={-1} className="inspector-phase-heading">
            <span className="inspector-phase-dot" aria-hidden="true" />
            {phaseGroup && <><span className="inspector-phase-group">{phaseGroup}</span><span aria-hidden="true">/</span></>}
            <span className="inspector-phase-title">{activeTitle}</span>
          </h2>
          <button type="button" className="inspector-expand" ref={expandButtonRef} aria-pressed={inspectorExpanded}
            aria-label={inspectorExpanded ? 'Exit full-screen inspector' : 'Expand inspector to full screen'}
            aria-keyshortcuts={inspectorExpanded ? 'Escape' : undefined}
            title={inspectorExpanded ? 'Exit Full Screen (Esc)' : 'Full Screen'}
            onClick={() => setInspectorExpanded(!inspectorExpanded)}>
            <ExpandIcon size={16} aria-hidden="true" />
          </button>
        </header>
        <div key={inParsingLab ? 'parsing-lab' : stage} ref={inspectorContentRef} className="workspace-tab-content" role="region" tabIndex={0}
          id={`inspector-panel-${stage}`} aria-labelledby="active-phase-heading">
          {blockedStages.includes(stage) ? <CompilationHalt stage={haltedStage}
            reason={result.halt_reason} diagnostics={remaining} onOpenFix={() => {
              navigateStage('fix')
              requestAnimationFrame(() => phaseHeadingRef.current?.focus({ preventScroll: true }))
            }} /> : <>
          {stage === 'parser' && <Suspense fallback={<section className="panel empty-state" role="status">Loading AST inspector…</section>}>
            <AstGraphCanvas theme={theme} tree={result?.ast_tree} sourceCode={code} compilationId={compiler.compilationId}
              compiling={running || status === 'Compiling'} selectLine={selectLine} highlightLine={highlightLine} />
          </Suspense>}
          {inParsingLab && <Suspense fallback={<section className="panel empty-state" role="status">Loading parser…</section>}>
            <ParsingLabView statements={statements} lab={activeStatement} section={stage} mode={parserMode} onModeChange={setParserMode}
              sourceCode={code} selection={parserSelection} onStatementChange={chooseStatement} />
          </Suspense>}
          {stage === 'lexer' && <TokensView tokens={result?.tokens ?? []} selectToken={selectToken}
            highlightToken={highlightToken} />}
          {stage === 'semantic' && <SymbolsView symbols={result?.symbols ?? result?.symbol_table ?? []} selectLine={selectLine}
            highlightLine={highlightLine} />}
          {stage === 'tac' && <TacIrView instructions={result?.tac_ir}
            optimizedInstructions={result?.optimized_tac} optimizationLog={result?.optimization_log}
            stats={result?.optimization_stats}
            highlightLine={highlightLine} selectLine={selectLine} />}
          {stage === 'fix' && <DiffFixView sourceCode={code} analyzed={Boolean(result)} lastBuggySession={comparison}
            repairs={applied ? lastBuggySession.diagnostics.length : suggestedRepairs}
            diagnostics={diagnostics} selectLine={selectLine}
            applied={applied}
            canApply={Boolean(canApply)} onApplyFix={() => {
              if (!canApply) return
              setLastBuggySession(buggySnapshot(result))
              setAutoFix(true)
              updateSource(suggestedSource)
              analyze(true)
            }} />}
          {stage === 'codegen' && <div className="codegen-output">
            <CodegenView code={result?.generated_python} />
            <ExecutionTerminal execution={result?.execution_output} running={running}
              onRepair={canRepair ? () => changeAutoFix(true) : undefined} />
          </div>}
          </>}
        </div>
      </section>
      </div>
    </main>
  </div>
}
