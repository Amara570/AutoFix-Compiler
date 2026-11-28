import { useEffect, useRef, useState } from 'react'
import Editor, { loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'
import 'monaco-editor/esm/vs/editor/contrib/hover/browser/hoverContribution'
import 'monaco-editor/esm/vs/editor/contrib/clipboard/browser/clipboard'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution'
import { FileCode2, Radio } from 'lucide-react'

self.MonacoEnvironment = { getWorker: () => new EditorWorker() }
loader.config({ monaco })
monaco.editor.defineTheme('autofix-carbon', {
  base: 'vs-dark',
  inherit: true,
  rules: [
    { token: 'comment', foreground: '8CA6A5' },
    { token: 'keyword', foreground: '6EE7B7' },
    { token: 'string', foreground: 'A7F3D0' },
    { token: 'number', foreground: 'FCD38D' },
    { token: 'operator', foreground: '5EEAD4' },
  ],
  colors: {
    'editor.background': '#050B0E',
    'editor.foreground': '#E7F2EF',
    'editorGutter.background': '#050B0E',
    'editor.lineHighlightBackground': '#0F1A20',
    'editorLineNumber.foreground': '#8CA6A5',
    'editorLineNumber.activeForeground': '#6EE7B7',
    'editorCursor.foreground': '#2DD4BF',
    'editor.selectionBackground': '#10B98145',
    'editor.inactiveSelectionBackground': '#10B9812B',
    'editor.selectionHighlightBackground': '#10B98126',
    'editor.wordHighlightBackground': '#14B8A630',
    'editorBracketMatch.background': '#10B98126',
    'editorBracketMatch.border': '#2DD4BF',
    'editorHoverWidget.background': '#0A1216',
    'editorHoverWidget.border': '#16262E',
    'editorWidget.background': '#0A1216',
    'editorWidget.border': '#16262E',
    'editorSuggestWidget.background': '#0A1216',
    'editorSuggestWidget.selectedBackground': '#0F1A20',
    'editorError.foreground': '#EF4444',
    'editorWarning.foreground': '#F59E0B',
    'focusBorder': '#2DD4BF',
  },
})
monaco.languages.register({ id: 'autofix' })
monaco.languages.setMonarchTokensProvider('autofix', {
  tokenizer: { root: [
    [/(?:#|\/\/).*$/, 'comment'], [/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/, 'string'],
    [/\b(?:if|else|while|print|let|var|true|false|env)\b/, 'keyword'], [/\b\d+(?:\.\d+)?\b/, 'number'],
    [/[{}()]/, '@brackets'], [/[+*/=<>!-]+/, 'operator'],
  ] },
})

function detectLanguage(code) {
  if (/^\s*(?:let|var)\s+\w+\s*=|^\s*(?:if|while|else)\b[^\n]*\{/m.test(code)) return 'autofix'
  const source = code.replace(/(?:\b[fFrR]{1,2})?(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|#[^\n]*/g,
    token => /^[fF]/.test(token) || /^[rR][fF]/.test(token) ? ' True ' : ' ')
  return /^\s*(?:(?:async\s+)?(?:def|for|class)\s|(?:import|from|return)\b|(?:if|elif|else|while|with|try|except|match|case|finally)\b[^\n]*:)|\b(?:True|False|None|and|or|not)\b|\*\*|%|\/\/\s*[+\-.(\d]/m.test(source)
    ? 'python' : 'autofix'
}

export default function CodeEditorPane({ code, setCode, onPaste, onEditorLine, language, diagnostics, selection, run, status }) {
  const editorLanguage = language ?? detectLanguage(code ?? '')
  const [editor, setEditor] = useState(null)
  const highlights = useRef(null)
  const gutters = useRef(null)
  const runRef = useRef(run)
  const changeRef = useRef(setCode)
  const pasteRef = useRef(onPaste)
  const lineRef = useRef(onEditorLine)
  const codeRef = useRef(code ?? '')
  runRef.current = run
  changeRef.current = setCode
  pasteRef.current = onPaste
  lineRef.current = onEditorLine
  codeRef.current = code ?? ''

  function mount(instance) {
    instance.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => runRef.current())
    let previousLineCount = instance.getModel().getLineCount()
    let previousLength = instance.getModel().getValueLength()
    const changes = instance.onDidChangeModelContent(event => {
      const model = instance.getModel()
      const value = model.getValue()
      const lineCount = model.getLineCount()
      const replacedBuffer = previousLength > 0 && event.changes.some(change =>
        change.rangeOffset === 0 && change.rangeLength === previousLength)
      const reset = event.isFlush || replacedBuffer || Math.abs(lineCount - previousLineCount) > 2
      previousLineCount = lineCount
      previousLength = model.getValueLength()
      if (value !== codeRef.current) changeRef.current(value, reset)
    })
    const paste = instance.onDidPaste(() => pasteRef.current())
    const click = instance.onMouseDown(({ target }) => {
      if (target.position && [monaco.editor.MouseTargetType.CONTENT_TEXT, monaco.editor.MouseTargetType.CONTENT_EMPTY,
        monaco.editor.MouseTargetType.GUTTER_LINE_NUMBERS].includes(target.type)) {
        lineRef.current?.(target.position.lineNumber, target.position.column)
      }
    })
    instance.onDidDispose(() => {
      changes.dispose()
      paste.dispose()
      click.dispose()
    })
    highlights.current = instance.createDecorationsCollection()
    gutters.current = instance.createDecorationsCollection()
    setEditor(instance)
  }

  useEffect(() => {
    const model = editor?.getModel()
    if (!model) return
    const markers = diagnostics.flatMap(issue => {
      if (issue.line < 1 || issue.line > model.getLineCount()) return []
      const lineEnd = model.getLineMaxColumn(issue.line)
      const startColumn = Math.min(issue.column ?? (model.getLineFirstNonWhitespaceColumn(issue.line) || 1), lineEnd)
      return [{ code: issue.code, source: 'AutoFix', message: issue.message,
        severity: issue.severity === 'ERROR' ? monaco.MarkerSeverity.Error : monaco.MarkerSeverity.Warning,
        startLineNumber: issue.line, endLineNumber: issue.line, startColumn,
        endColumn: issue.column ? Math.min(startColumn + 1, lineEnd) : lineEnd }]
    })
    monaco.editor.setModelMarkers(model, 'autofix', markers)
    gutters.current.set(markers.map(marker => ({
      range: new monaco.Range(marker.startLineNumber, 1, marker.startLineNumber, 1),
      options: { isWholeLine: true, linesDecorationsClassName: marker.severity === monaco.MarkerSeverity.Error ? 'gutter-error' : 'gutter-warning' },
    })))
  }, [editor, diagnostics, code])

  useEffect(() => {
    const model = editor?.getModel()
    if (!model) return
    const line = selection?.line
    if (!line || line < 1 || line > model.getLineCount()) { highlights.current.clear(); return }
    const range = model.validateRange(new monaco.Range(
      line, selection.column ?? 1, selection.endLine ?? line, selection.endColumn ?? 1,
    ))
    const options = range.isEmpty()
      ? { isWholeLine: true, className: 'source-highlight' }
      : { inlineClassName: 'token-source-highlight' }
    highlights.current.set([{ range, options }])
    editor.revealRangeInCenterIfOutsideViewport(range)
    if (selection.focus) { editor.setPosition(range.getStartPosition()); editor.focus() }
  }, [editor, selection, code])

  return <section className="panel editor-pane" aria-label="Source editor">
    <header className="panel-heading source-heading">
      <h2><FileCode2 size={16} />Source Editor</h2>
      <span className="editor-sync"><Radio size={13} />{editorLanguage === 'python' ? 'Python' : 'AutoFix'} Mode • Live Sync {status === 'Ready' ? 'Active' : status}</span>
    </header>
    <div className="editor-area"><Editor height="100%" theme="autofix-carbon" language={editorLanguage} value={code ?? ''}
      onMount={mount}
      options={{ ariaLabel: 'AutoFix source code', fontFamily: 'JetBrains Mono, Consolas, monospace',
        fontSize: 14, lineHeight: 24, minimap: { enabled: false }, padding: { top: 16 },
        scrollBeyondLastLine: false, automaticLayout: true, glyphMargin: true, tabSize: 4 }} /></div>
  </section>
}
