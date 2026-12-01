import { useCallback, useEffect, useRef, useState } from 'react'

export default function useCompiler(code, autoFix, enabled, sourceRef) {
  const [result, setResult] = useState(null)
  const [status, setStatus] = useState('Ready')
  const [running, setRunning] = useState(false)
  const [compilationId, setCompilationId] = useState(0)
  const latest = useRef({ autoFix, enabled })
  const pending = useRef(null)
  const timer = useRef(null)
  const recorded = useRef(null)
  latest.current = { autoFix, enabled }
  const input = useCallback(() => ({ ...latest.current, code: sourceRef.current }), [sourceRef])

  const reset = useCallback(() => {
    clearTimeout(timer.current)
    pending.current?.controller.abort()
    pending.current = null
    recorded.current = null
    setResult(null)
    setRunning(false)
    setStatus('Ready')
  }, [])

  const request = useCallback(async (runOutput, repairOverride) => {
    if (repairOverride !== undefined) latest.current.autoFix = repairOverride
    const snapshot = input()
    if (!snapshot.enabled || snapshot.code === null) return
    if (pending.current?.manual && (!runOutput || matches(pending.current.input, snapshot))) return
    clearTimeout(timer.current)
    pending.current?.controller.abort()
    const job = { controller: new AbortController(), manual: runOutput, input: snapshot }
    pending.current = job
    setCompilationId(id => id + 1)
    if (runOutput) setRunning(true)
    setStatus(runOutput ? 'Running' : 'Compiling')
    try {
      const response = await fetch((import.meta.env.VITE_API_URL || "").replace(/\/$/, "") + "/api/compile", {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        signal: job.controller.signal,
        body: JSON.stringify({ code: job.input.code, auto_fix: job.input.autoFix, run_output: runOutput }),
      })
      if (!response.ok) throw new Error(response.status === 422 ? 'Source exceeds the editor limit' : `Request failed (${response.status})`)
      const data = await response.json()
      if (pending.current !== job || job.controller.signal.aborted || !matches(job.input, input())) return
      recorded.current = job.input
      setResult({ ...data, execution_output: runOutput ? data.execution_output : null, input: job.input })
      const blocked = !data.execution_output && data.remaining_diagnostics.some(issue => issue.severity === 'ERROR' || issue.code === 'SEC001')
      const failed = data.execution_output && data.execution_output.exit_code !== 0
      setStatus(data.generated_python && !blocked && !failed ? 'Ready' : 'Needs attention')
    } catch (error) {
      if (pending.current === job && !job.controller.signal.aborted && matches(job.input, input())) {
        const issue = { severity: 'ERROR', code: 'API001', line: 1, message: error.message }
        setResult({ input: job.input, original_source: job.input.code, fixed_source: job.input.code,
          generated_python: '', ast_tree: null, symbol_table: [], tokens: [], execution_output: null,
          diagnostics: [issue], remaining_diagnostics: [issue] })
        setStatus(error.message)
      }
    } finally {
      if (pending.current === job) {
        pending.current = null
        if (runOutput) {
          setRunning(false)
          if (!matches(job.input, input())) timer.current = setTimeout(() => request(false), 600)
        }
      }
    }
  }, [input])

  useEffect(() => {
    clearTimeout(timer.current)
    if (!enabled || code === null) return
    const snapshot = input()
    if (pending.current && !matches(pending.current.input, snapshot)) {
      pending.current?.controller.abort()
      pending.current = null
      setRunning(false)
    }
    if (pending.current || matches(recorded.current, snapshot)) return
    timer.current = setTimeout(() => request(false), 600)
    return () => clearTimeout(timer.current)
  }, [code, autoFix, enabled, input, request])

  useEffect(() => () => pending.current?.controller.abort(), [])
  const run = useCallback(() => request(true), [request])
  const analyze = useCallback(repairOverride => request(false, repairOverride), [request])
  return { result, current: matches(result?.input, { code, autoFix }), status, running, compilationId, run, analyze, reset }
}

function matches(a, b) {
  return a?.code === b.code && a?.autoFix === b.autoFix
}
