import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import LandingPage from './components/LandingPage.jsx'
import TopNav from './components/TopNav.jsx'
import ControlToolbar from './components/ControlToolbar.jsx'
import InspectorTabs from './components/InspectorTabs.jsx'
import TokenVisualizer from './components/TokenVisualizer.jsx'
import SemanticPanel from './components/SemanticPanel.jsx'
import DiffFixView from './components/DiffFixView.jsx'
import CodegenView from './components/CodegenView.jsx'
import TacIrView from './components/TacIrView.jsx'
import { ExecutionTerminal, markRepairs } from './components/RightInspector.jsx'
import useCompiler from './useCompiler.js'

const CodeEditorPane = lazy(() => import('./components/CodeEditorPane.jsx'))
const AstGraphCanvas = lazy(() => import('./components/AstGraphCanvas.jsx'))

function countNodes(tree) {
  return tree ? 1 + tree.children.reduce((total, child) => total + countNodes(child), 0) : 0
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

export default function App() {
  const [showStudio, setShowStudio] = useState(false)
  const [code, setCode] = useState(null)
  const sourceRef = useRef(null)
  const requestedSample = useRef(null)
  const [sample, setSample] = useState('')
  const [samples, setSamples] = useState([])
  const [sampleError, setSampleError] = useState(false)
  const [autoFix, setAutoFix] = useState(false)
  const [stage, setStage] = useState('parser')
  const [selection, setSelection] = useState(null)
  const [lastBuggySession, setLastBuggySession] = useState(null)
  const compiler = useCompiler(code, autoFix, showStudio, sourceRef)
  const { current, status, running, run, analyze, reset } = compiler
  const result = current ? compiler.result : null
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
    fetch('/api/samples', { signal: controller.signal })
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

  function updateSource(value, resetAutoFix = false) {
    if (resetAutoFix) changeAutoFix(false)
    if (sourceRef.current === value) return
    reset()
    sourceRef.current = value
    setSelection(null)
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

  const diagnostics = markRepairs(result?.diagnostics ?? [], result?.remaining_diagnostics ?? [])
  const suggestedSource = result?.suggested_fixed_source
  const suggestedRepairs = result?.suggested_repairs_count ?? 0
  const canApply = current && !running && suggestedRepairs > 0 && suggestedSource !== result.original_source
  const counts = {
    lexer: result?.tokens.length,
    parser: countNodes(result?.ast_tree),
    semantic: result?.symbol_table.length,
    tac: result?.tac_ir?.length,
    fix: diagnostics.filter(issue => issue.repaired).length,
  }
  const remaining = result?.remaining_diagnostics ?? []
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

  return <div className="studio studio-enter">
    <TopNav home={() => setShowStudio(false)} />
    <ControlToolbar {...{ samples, sample, loadSample, clear, autoFix, running }} setAutoFix={changeAutoFix}
      run={runAndShow} issues={diagnostics.length} fixed={counts.fix} ready={Boolean(result)} />
    <main className="studio-workspace">
      <Suspense fallback={<section className="panel empty-state" role="status">Loading source editor…</section>}>
        <CodeEditorPane code={code} setCode={updateSource} onPaste={() => changeAutoFix(false)}
          language={result?.language}
          diagnostics={current ? diagnostics : []}
          selection={selection} run={runAndShow} status={sampleError && code == null ? 'Presets unavailable' : status} />
      </Suspense>
      <section className="workspace-inspector" aria-label="Compiler inspector">
        <InspectorTabs stage={stage} setStage={next => { setSelection(null); setStage(next) }} counts={counts} />
        <div key={stage} className="workspace-tab-content" role="tabpanel" tabIndex={0}
          id={`inspector-panel-${stage}`} aria-labelledby={`inspector-tab-${stage}`}>
          {stage === 'parser' && <Suspense fallback={<section className="panel empty-state" role="status">Loading AST inspector…</section>}>
            <AstGraphCanvas tree={result?.ast_tree} selectLine={selectLine} highlightLine={highlightLine} />
          </Suspense>}
          {stage === 'lexer' && <TokenVisualizer tokens={result?.tokens ?? []} selectLine={selectLine}
            highlightLine={highlightLine} />}
          {stage === 'semantic' && <SemanticPanel symbols={result?.symbol_table ?? []} selectLine={selectLine}
            highlightLine={highlightLine} />}
          {stage === 'tac' && <TacIrView instructions={result?.tac_ir}
            optimized={Boolean(result && result.fixed_source !== result.original_source)}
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
        </div>
      </section>
    </main>
  </div>
}
