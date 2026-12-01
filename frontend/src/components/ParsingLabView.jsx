import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, Layers3, ListTree, ScanLine } from 'lucide-react'
import '../index.css'

const grammarSamples = [
  { title: "Arithmetic Expressions (E → T E')", grammar: 'E -> E + T | T\nT -> T * F | F\nF -> ( E ) | id | num', input: 'id + num * id' },
  { title: 'Balanced Parentheses (S → ( S ) S | ε)', grammar: 'S -> ( S ) S | eps', input: '( ( ) )' },
  { title: 'Context-Free a^n b^n (S → a S b | ε)', grammar: 'S -> a S b | eps', input: 'a a b b' },
  { title: 'If-Else Statement Grammar', grammar: 'S -> if ( id ) id Else\nElse -> else id | eps', input: 'if ( id ) id else id' },
  { title: 'Invalid String Rejection Demo (S → a S b | ε)', grammar: 'S -> a S b | eps', input: 'a a b' },
]

function production(detail) {
  const [head, body] = detail.split(' → ')
  return { head, symbols: body.split(' ') }
}

function stepProduction(row, fallback) {
  if (!row.production) return production(fallback)
  const { head, body } = row.production
  return { head, symbols: body.length ? body : ['ε'] }
}

function reduction(row) {
  const [number, rule] = row.detail.split(' · ')
  const { head, symbols } = stepProduction(row, rule)
  return { number, head, symbols, count: symbols[0] === 'ε' ? 0 : symbols.length }
}

// Trace rows are snapshots taken before the action. Replay earlier decisions
// so the tree and stack show the same parser state as the highlighted row.
function replay(rows, step, isLR, tokens, startSymbol = 'S') {
  const start = { id: 'start', symbol: startSymbol }
  const roots = isLR ? [] : [start]
  const stack = isLR ? roots : [start]
  let activeId
  for (const row of rows.slice(0, step)) {
    if (row.action === 'Expand') {
      const node = stack.pop()
      const { symbols } = stepProduction(row, row.detail)
      node.children = symbols.map((symbol, index) => ({ id: `${row.step}-${index}`, symbol, addedAt: row.step }))
      if (symbols[0] !== 'ε') stack.push(...[...node.children].reverse())
      activeId = node.id
    } else if (row.action === 'Match') {
      const node = stack.pop()
      node.matched = true
      activeId = node.id
    } else if (row.action === 'Shift') {
      activeId = row.step
      stack.push({ id: activeId, symbol: tokens[row.input_index], state: row.target, matched: true, addedAt: row.step })
    } else if (row.action === 'Reduce') {
      const { head, count } = reduction(row)
      const children = count ? stack.splice(-count) : [{ id: `${row.step}-epsilon`, symbol: 'ε', addedAt: row.step }]
      activeId = row.step
      stack.push({ id: activeId, symbol: head, state: row.target, children, addedAt: row.step })
    }
  }
  return { roots, stack, activeId }
}

function traceSnapshot(row, stack, tokens, isLR, includeInput = false) {
  const input = includeInput ? row.input ?? tokens.slice(row.input_index) : undefined
  if (isLR) {
    return { ...row, input, state_stack: row.state_stack ?? ['I0', ...stack.map(node => node.state)],
      symbol_stack: row.symbol_stack ?? stack.map(node => node.symbol) }
  }
  return { ...row, input, stack: row.stack ?? ['$', ...stack.map(node => node.symbol)] }
}

function useViewportSize() {
  const ref = useRef(null)
  const [size, setSize] = useState({ width: 240, height: 120 })
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setSize({ width: Math.max(1, width), height: Math.max(1, height) })
    })
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return [ref, size]
}

function TokenTape({ tokens, cursor }) {
  const [viewport, { width }] = useViewportSize()
  const cell = Math.max(42, Math.min(72, Math.floor(width / Math.min(tokens.length, 8))))
  const offset = Math.max(0, Math.min(cursor * cell - (width - cell) / 2, tokens.length * cell - width))
  const first = Math.max(0, Math.floor(offset / cell) - 2)
  const last = Math.min(tokens.length, Math.ceil((offset + width) / cell) + 2)
  const pointer = 1 + (cursor + 0.5) * cell - offset
  return <section className="sim-card sim-tape-card">
    <h3><ScanLine size={14} aria-hidden="true" /> Input Token Tape
      <span>{Math.floor(offset / cell) + 1}–{Math.min(tokens.length, Math.ceil((offset + width) / cell))} / {tokens.length}</span>
    </h3>
    <div className="sim-tape" role="group" aria-label={`Input token tape, lookahead ${tokens[cursor]}`}>
      <div className="sim-tape-viewport" ref={viewport}>
        <div className="sim-tape-track" style={{ transform: `translateX(${-offset}px)` }}>
          {tokens.slice(first, last).map((token, relativeIndex) => {
            const index = first + relativeIndex
            const consumed = index < cursor
            return <div key={index} className={`sim-token-slot ${consumed ? 'sim-consumed' : ''}`}
              style={{ left: index * cell, width: cell }} aria-current={index === cursor ? 'true' : undefined}>
              <div className="sim-token">
                <span>{token}</span>{consumed && <small aria-hidden="true">✓</small>}
              </div>
            </div>
          })}
        </div>
      </div>
      <span className="sim-lookahead transition-all duration-300 ease-out" style={{ left: pointer }} aria-hidden="true">▲ LOOKAHEAD</span>
    </div>
  </section>
}

function ParserStack({ row, nodes, isLR, terminals, previousAction }) {
  const values = isLR ? row.state_stack : row.stack
  const bucket = useRef(null)
  const viewport = useRef(null)
  const exiting = useRef(null)
  const positions = useRef(new Map())
  const handleSize = row.action === 'Reduce' ? reduction(row).count : 0
  useLayoutEffect(() => {
    const scrollTop = viewport.current.scrollTop
    const prior = positions.current
    const next = new Map()
    const motion = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    for (const item of bucket.current.children) {
      const top = item.offsetTop
      const id = item.dataset.item
      next.set(id, { top, height: item.offsetHeight, item })
      const delta = prior.get(id)?.top - top
      if (motion && delta) item.animate([{ translate: `0 ${delta}px` }, { translate: '0 0' }],
        { duration: 300, easing: 'ease-out' })
    }
    exiting.current.replaceChildren()
    if (motion) for (const [id, { top, height, item }] of prior) {
      if (next.has(id) || top + height < scrollTop || top - scrollTop > viewport.current.clientHeight) continue
      const ghost = item.cloneNode(true)
      ghost.classList.add('sim-stack-exit')
      ghost.style.top = `${top - scrollTop}px`
      ghost.addEventListener('animationend', () => ghost.remove(), { once: true })
      exiting.current.append(ghost)
    }
    positions.current = next
  }, [row.step])
  return <section className="sim-card sim-stack-card">
    <h3><Layers3 size={14} aria-hidden="true" /> Parser Stack <span className="sim-depth">Depth: {nodes.length}</span></h3>
    <div className="sim-stack-shell">
    <div className="sim-stack-scroll" ref={viewport} tabIndex={0} role="region" aria-label="Parser stack, top item first">
      <ol className="sim-stack" ref={bucket}>
        {[...values].reverse().map((value, index) => {
          const position = values.length - 1 - index
          const symbol = isLR ? row.symbol_stack[position - 1] ?? '$' : value
          const kind = position === 0 ? 'base' : terminals.includes(symbol) ? 'terminal' : 'nonterminal'
          const motion = index === 0 && previousAction === 'Reduce' ? 'sim-merge' : ''
          const id = nodes[position - 1]?.id ?? 'base'
          return <li key={id} data-item={id}
            className={`sim-stack-item sim-${kind} ${motion} ${index < handleSize ? 'sim-handle' : ''} transition-all duration-300`}>
            <span>{isLR ? <><small>State</small> {value}</> : value}</span>
            {isLR && symbol && <span className="sim-symbol"><small>Symbol</small> {symbol}</span>}
            {index === 0 && <span className="sim-top">← TOP</span>}
            {index < handleSize && <span className="sim-reducing">REDUCING</span>}
          </li>
        })}
      </ol>
    </div>
    <ul ref={exiting} className="sim-stack-exits" aria-hidden="true" />
    </div>
  </section>
}

function Decision({ row, lookahead, isLR, playing, start }) {
  let before, after, explanation, rule
  switch (row.action) {
    case 'Expand': {
      const { head, symbols } = stepProduction(row, row.detail)
      before = `Expand ${head}`
      after = symbols.join(' ')
      rule = row.detail
      explanation = `The predictive table selects this production for ${head} with lookahead ${lookahead}.`
      break
    }
    case 'Reduce': {
      const { number, head, symbols, count } = reduction(row)
      before = count ? `Pop [${symbols.join(', ')}]` : 'Pop none'
      after = `Push ${head} · ${row.target}`
      rule = row.detail
      explanation = `Lookahead ${lookahead} in ${row.state_stack.at(-1)} triggers ${number}. GOTO sets the new state.`
      break
    }
    case 'Shift':
      before = `Read ${lookahead}`
      after = `Push ${lookahead} · ${row.target}`
      explanation = `ACTION for ${row.state_stack.at(-1)} and ${lookahead} shifts the token and advances the tape.`
      break
    case 'Match':
      before = `Match ${lookahead}`
      after = 'Pop and advance'
      explanation = `Lookahead ${lookahead} matches the terminal at the top of the stack.`
      break
    case 'Accept':
      before = isLR ? `Start symbol ${start}` : 'Stack marker $'
      after = 'Input accepted'
      explanation = 'The parser reached the end marker after recognizing the statement.'
      break
    case 'Error':
      before = `Read ${lookahead}`
      after = 'Stop parsing'
      explanation = row.detail
      break
  }
  return <section className="sim-card sim-decision" aria-live={playing ? 'off' : 'polite'}>
    <h3>Step Explanation</h3>
    <div className="sim-decision-body" key={row.step}>
      <span className={`parsing-action parsing-action-${row.action.toLowerCase()}`}>{row.action}</span>
      <div className="sim-formula"><strong>{before}</strong><ArrowRight size={16} aria-hidden="true" /><strong>{after}</strong></div>
      {rule && <div className="sim-rule">{rule}</div>}
      <p>{row.explanation ?? explanation}</p>
    </div>
  </section>
}

function treeLayout(roots, isLR) {
  const nodes = []
  const pending = roots.map(node => ({ node, depth: 0 })).reverse()
  const points = new Map()
  let leaves = 0, maxDepth = 0, spacing = 54
  while (pending.length) {
    const point = pending.pop()
    const { node, depth } = point
    point.width = Math.max(30, node.symbol.length * 6.5 + 16)
    spacing = Math.max(spacing, point.width + 12)
    if (!node.children?.length) point.column = leaves++
    maxDepth = Math.max(maxDepth, depth)
    points.set(node.id, point)
    nodes.push(point)
    for (let index = (node.children?.length ?? 0) - 1; index >= 0; index--) {
      pending.push({ node: node.children[index], depth: depth + 1 })
    }
  }
  const edges = []
  for (let index = nodes.length - 1; index >= 0; index--) {
    const point = nodes[index]
    const children = point.node.children?.map(child => points.get(child.id)) ?? []
    if (children.length) point.column = (children[0].column + children.at(-1).column) / 2
    point.height = children.reduce((height, child) => Math.max(height, child.height + 1), 0)
    point.x = (point.column + 0.5) * spacing
    point.y = 19 + 40 * (isLR ? maxDepth - point.height : point.depth)
    for (const child of children) edges.push({ parent: point, child })
  }
  return { points, nodes, edges, width: Math.max(1, leaves) * spacing, height: 38 + 40 * maxDepth }
}

function ParseTree({ roots, activeId, step, isLR, terminals }) {
  const [viewport, size] = useViewportSize()
  const [selectedId, setSelectedId] = useState(null)
  const [focused, setFocused] = useState(false)
  const layout = useMemo(() => treeLayout(roots, isLR), [roots, isLR])
  const selected = layout.points.get(selectedId)
  const focus = selected ?? layout.points.get(activeId) ?? layout.nodes[0]
  const scale = focused ? 1 : Math.min(1, size.width / layout.width, size.height / layout.height)
  const x = focused && focus ? size.width / 2 - focus.x : (size.width - layout.width * scale) / 2
  const y = focused && focus ? size.height / 2 - focus.y : isLR ? size.height - layout.height * scale : 0
  const terminalSet = new Set(terminals)

  return <section className="sim-card sim-tree-card">
    <header className="sim-tree-header">
      <h3><ListTree size={14} aria-hidden="true" /> Visual Parse Tree</h3>
      {!!roots.length && <button type="button" aria-pressed={focused} onClick={() => setFocused(!focused)}>
        {focused ? 'Fit tree' : 'Focus node'}
      </button>}
    </header>
    <div className="sim-svg-viewport" ref={viewport}>
      {!roots.length ? <p>Subtrees appear as tokens shift and reduce.</p> :
        <svg width="100%" height="100%" viewBox={`0 0 ${size.width} ${size.height}`} role="group"
          aria-label={isLR ? 'Bottom-up parse tree' : 'Top-down parse tree'}>
          <g className="sim-svg-camera" style={{ transform: `translate(${x}px, ${y}px) scale(${scale})` }}>
            {layout.edges.map(({ parent, child }) => {
              const middle = (parent.y + child.y) / 2
              const path = `M ${parent.x} ${parent.y} C ${parent.x} ${middle}, ${child.x} ${middle}, ${child.x} ${child.y}`
              const fresh = (isLR ? parent.node : child.node).addedAt === step
              return <path key={child.node.id} d={path} className={`sim-svg-edge ${fresh ? 'sim-svg-edge-new' : ''}`}
                style={{ d: `path("${path}")` }} stroke={fresh ? 'var(--emerald)' : 'var(--parse-edge)'} />
            })}
            {layout.nodes.map(({ node, x: left, y: top, width }) => {
              const active = node.id === activeId
              const terminal = terminalSet.has(node.symbol) || node.symbol === 'ε'
              return <g key={node.id} className={`sim-svg-node ${terminal ? 'sim-svg-terminal' : ''}`}
                data-active={active} role="button" tabIndex={0}
                aria-label={`${node.symbol}, ${terminal ? 'terminal' : 'nonterminal'}`}
                aria-pressed={node.id === selectedId}
                onClick={() => setSelectedId(node.id)}
                onKeyDown={event => {
                  if (event.key !== 'Enter' && event.key !== ' ') return
                  event.preventDefault()
                  setSelectedId(node.id)
                }}
                style={{ transform: `translate(${left}px, ${top}px)` }}>
                <rect x={-width / 2} y="-11" width={width} height="22" rx="10" />
                <text textAnchor="middle" dominantBaseline="central">{node.symbol}</text>
              </g>
            })}
          </g>
        </svg>}
    </div>
    {focus && <small className="sim-tree-selection">
      {selected ? 'Selected' : 'Active'} <code>{focus.node.symbol}</code>
      {focus.node.children?.length ? ` → ${focus.node.children.map(node => node.symbol).join(' ')}` : ''}
    </small>}
  </section>
}

function Simulator({ lab, row, replayed, previousAction, isLR, playing }) {
  return <>
    <TokenTape tokens={lab.tokens} cursor={row.input_index} />
    <div className="sim-workspace">
      <ParserStack key={isLR ? 'lr' : 'll'} row={row} nodes={replayed.stack} isLR={isLR} terminals={lab.terminals}
        previousAction={previousAction} />
      <div className="sim-workspace-detail">
        <Decision row={row} lookahead={lab.tokens[row.input_index]} isLR={isLR} playing={playing} start={lab.start ?? 'S'} />
      </div>
    </div>
  </>
}

function activeLookup(row, lab, isLR) {
  if (row.table_cell) {
    return isLR ? { action: row.table_cell, goto: row.goto_cell } : { predictive: row.table_cell }
  }
  const terminal = lab.tokens[row.input_index]
  if (isLR) {
    const action = { row: row.state_stack.at(-1), column: terminal }
    if (row.action !== 'Reduce') return { action }
    const { head, count } = reduction(row)
    return { action, goto: { row: row.state_stack.at(-count - 1), column: head } }
  }
  const symbol = row.stack.at(-1)
  return Object.hasOwn(lab.ll1_table, symbol) ? { predictive: { row: symbol, column: terminal } } : {}
}

function Matrix({ title, rowLabel, columns, rows, active }) {
  const viewport = useRef(null)
  const cell = useRef(null)
  useEffect(() => {
    if (!cell.current) return
    const scroll = viewport.current
    const area = scroll.getBoundingClientRect()
    const bounds = cell.current.getBoundingClientRect()
    if (bounds.top < area.top || bounds.bottom > area.bottom) scroll.scrollTop += bounds.top - area.top - 32
  }, [active?.row, active?.column])
  if (columns.length > 5) {
    return <div className="parsing-card">
      {Array.from({ length: Math.ceil(columns.length / 5) }, (_, index) => {
        const part = columns.slice(index * 5, (index + 1) * 5)
        return <Matrix key={index} title={`${title} · ${part.join(' ')}`} rowLabel={rowLabel}
          columns={part} rows={rows} active={part.includes(active?.column) ? active : undefined} />
      })}
    </div>
  }
  return <div className="parsing-table-scroll" ref={viewport} tabIndex={0} role="region" aria-label={title}>
    <table>
      <caption>{title}</caption>
      <thead><tr><th scope="col">{rowLabel}</th>
        {columns.map(column => <th scope="col" key={column} className={column === active?.column ? 'sim-lookup-axis' : undefined}>{column}</th>)}
      </tr></thead>
      <tbody>{Object.entries(rows).map(([label, cells]) => <tr key={label}>
        <th scope="row" className={label === active?.row ? 'sim-lookup-axis' : undefined}>{label}</th>
        {columns.map(column => {
          const highlighted = label === active?.row && column === active?.column
          return <td key={column} ref={highlighted ? cell : null} aria-current={highlighted ? 'true' : undefined}
            className={highlighted ? 'sim-lookup-cell' : undefined}>{cells[column] ?? '—'}</td>
        })}
      </tr>)}</tbody>
    </table>
  </div>
}

function firstFollowRows(lab, isLR = false) {
  const sets = (isLR && lab.lr1_first_follow) || lab.first_follow
  return Object.fromEntries(Object.entries(sets).map(([symbol, { first, follow }]) =>
    [symbol, { FIRST: first.join(', '), FOLLOW: follow.join(', ') }]))
}

function LiveLookup({ lab, lookup, row, initiallyOpen }) {
  const miniMatrix = (title, label, selection, matrix) => <Matrix title={title} rowLabel={label}
    columns={[selection.column]} rows={{ [selection.row]: matrix[selection.row] }} active={selection} />
  const { predictive, action, goto } = lookup
  return <details className="sim-card sim-lookup" open={initiallyOpen || undefined}>
    <summary>Live Table Lookup</summary>
    <div className="sim-lookup-grid">
      {predictive && <>
        {miniMatrix('Predictive Table · M[Nonterminal, Terminal]', 'Nonterminal', predictive, lab.ll1_table)}
        <Matrix title="FIRST / FOLLOW" rowLabel="Nonterminal" columns={['FIRST', 'FOLLOW']}
          rows={{ [predictive.row]: firstFollowRows(lab)[predictive.row] }} active={{ row: predictive.row }} />
      </>}
      {action && miniMatrix('ACTION', 'State', action, lab.lr1_action)}
      {goto && miniMatrix('GOTO', 'State', goto, lab.lr1_goto)}
      {!predictive && !action && <p>{row.action === 'Match'
        ? 'The stack terminal matches the lookahead directly.'
        : row.action === 'Accept' ? 'The stack and input both reached the end marker.'
        : 'A terminal mismatch stopped the parser before a table lookup.'}</p>}
    </div>
  </details>
}

function Grammar({ rules, numbered, activeRule }) {
  const list = useRef(null)
  const active = useRef(null)
  useEffect(() => {
    if (!active.current) return
    const viewport = list.current.getBoundingClientRect()
    const box = active.current.getBoundingClientRect()
    if (box.top < viewport.top) list.current.scrollTop += box.top - viewport.top
    if (box.bottom > viewport.bottom) list.current.scrollTop += box.bottom - viewport.bottom
  }, [activeRule, rules])
  return <ol ref={list} className="max-h-40 space-y-0.5 overflow-auto font-mono text-xs" aria-label={numbered ? 'LR(1) productions' : 'LL(1) productions'}>
    {rules.map((rule, index) => <li key={`${index}-${rule}`} ref={rule === activeRule ? active : null}
      aria-current={rule === activeRule ? 'step' : undefined}
      className={`rounded border px-2 py-1 transition-colors [overflow-wrap:anywhere] ${rule === activeRule
        ? 'border-emerald-400/60 bg-emerald-500/[.15] text-emerald-900 dark:text-emerald-100 shadow-[inset_0_0_12px_#10b98130]'
        : 'border-transparent text-slate-700 dark:text-slate-300'}`}>
      <span className="mr-2 text-teal-800 dark:text-teal-300">{numbered ? `r${index}` : `${index + 1}.`}</span>{rule}
    </li>)}
  </ol>
}

function Trace({ rows, isLR, step, tokens }) {
  const scroll = useRef(null)
  const active = useRef(null)
  const current = Math.min(step, rows.length - 1)
  const compact = !rows[0].input
  const [pageOverride, setPageOverride] = useState(null)
  const pageSize = 20
  const page = pageOverride?.step === step ? pageOverride.value : Math.floor(current / pageSize)
  const pageCount = Math.ceil(rows.length / pageSize)
  const first = compact ? page * pageSize : 0
  const visible = useMemo(() => compact
    ? rows.slice(first, first + pageSize).map((row, index) =>
      traceSnapshot(row, replay(rows, first + index, isLR, tokens).stack, tokens, isLR, true))
    : rows, [compact, rows, first, isLR, tokens])

  useEffect(() => {
    const viewport = scroll.current
    const row = active.current
    if (!viewport || !row) return
    const area = viewport.getBoundingClientRect()
    const bounds = row.getBoundingClientRect()
    if (bounds.top < area.top) viewport.scrollTop += bounds.top - area.top
    if (bounds.bottom > area.bottom) viewport.scrollTop += bounds.bottom - area.bottom
  }, [current])

  return <>
    {compact && <div className="parsing-controls">
      <button type="button" disabled={page === 0} onClick={() => setPageOverride({ step, value: page - 1 })}>Previous trace page</button>
      <span className="parsing-progress">Page {page + 1} / {pageCount}</span>
      <button type="button" disabled={page + 1 === pageCount} onClick={() => setPageOverride({ step, value: page + 1 })}>Next trace page</button>
    </div>}
    <div className="parsing-table-scroll parsing-trace" ref={scroll} tabIndex={0} role="region"
    aria-label={isLR ? 'LR(1) stack execution trace' : 'LL(1) stack execution trace'}>
    <table>
      <caption>Stack Execution Trace</caption>
      <thead><tr><th scope="col">Step</th><th scope="col">{isLR ? 'State & Symbol Stack' : 'Stack'}</th>
        <th scope="col">Input Buffer</th><th scope="col">Action</th></tr></thead>
      <tbody>{visible.map(row => <tr key={row.step} ref={row.step === current + 1 ? active : null}
        aria-current={row.step === current + 1 ? 'step' : undefined} className={row.step === current + 1 ? 'parsing-active-row' : undefined}>
        <th scope="row">{row.step}</th>
        <td>{isLR ? <>
          <div><span className="parsing-stack-label">States</span> {row.state_stack.join(' ')}</div>
          <div><span className="parsing-stack-label">Symbols</span> {row.symbol_stack.join(' ') || '—'}</div>
        </> : row.stack.join(' ')}</td>
        <td>{row.input.join(' ')}</td>
        <td><span className={`parsing-action parsing-action-${row.action.toLowerCase()}`}>{row.action}</span>
          {row.detail && <div className="parsing-action-detail">{row.detail}</div>}</td>
      </tr>)}</tbody>
    </table>
    </div>
  </>
}

function ParsingTables({ lab, isLR, lookup }) {
  const gotoColumns = [...new Set(Object.values(lab.lr1_goto).flatMap(row => Object.keys(row)))]

  return <section className="parsing-card">
      <h4>{isLR ? 'LR(1) Parsing Tables' : 'LL(1) Parsing Table'}</h4>
      {isLR ? <>
        <Matrix title="ACTION" rowLabel="State" columns={lab.terminals} rows={lab.lr1_action} active={lookup.action} />
        <Matrix title="GOTO" rowLabel="State" columns={gotoColumns} rows={lab.lr1_goto} active={lookup.goto} />
      </> : <>
        <Matrix title="Predictive Parsing Matrix" rowLabel="Nonterminal" columns={lab.terminals} rows={lab.ll1_table} active={lookup.predictive} />
      </>}
  </section>
}

function customLab(payload, isLR) {
  return {
    ...payload,
    id: 'custom-cfg',
    grammar: isLR ? [] : payload.effective_grammar,
    lr1_grammar: isLR ? payload.effective_grammar : [],
    ll1_trace: isLR ? [] : payload.trace,
    lr1_trace: isLR ? payload.trace : [],
    ll1_table: isLR ? {} : payload.table,
    lr1_action: isLR ? payload.table.action : {},
    lr1_goto: isLR ? payload.table.goto : {},
    first_follow: Object.fromEntries(Object.entries(payload.first_sets).map(([head, first]) =>
      [head, { first, follow: payload.follow_sets[head] }])),
  }
}

function CustomGrammarForm({ isLR, onResult }) {
  const [sample, setSample] = useState('0')
  const [grammar, setGrammar] = useState(grammarSamples[0].grammar)
  const [input, setInput] = useState(grammarSamples[0].input)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const request = useRef(null)

  useEffect(() => () => request.current?.abort(), [])

  function clearResult() {
    request.current?.abort()
    request.current = null
    setBusy(false)
    setError('')
    onResult(null)
  }

  function loadSample(event) {
    const choice = event.target.value
    setSample(choice)
    if (choice === '') return
    clearResult()
    setGrammar(grammarSamples[Number(choice)].grammar)
    setInput(grammarSamples[Number(choice)].input)
  }

  async function parse(event) {
    event.preventDefault()
    clearResult()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    try {
      const response = await fetch((import.meta.env.VITE_API_URL || "").replace(/\/$/, "") + "/api/parse-cfg", {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ grammar_text: grammar, input_string: input, mode: isLR ? 'lr1' : 'll1' }),
        signal: controller.signal,
      })
      const payload = await response.json()
      if (!response.ok) {
        throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Check the grammar and input length, then try again.')
      }
      if (!controller.signal.aborted) onResult(customLab(payload, isLR))
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message)
    } finally {
      if (request.current === controller) {
        request.current = null
        setBusy(false)
      }
    }
  }

  const field = 'w-full rounded-md border border-teal-400/25 bg-white dark:bg-[#050B0E] px-2 py-1.5 font-mono text-xs text-slate-900 dark:text-slate-100'
  const label = 'grid min-w-0 gap-1 text-xs font-medium text-teal-800 dark:text-teal-200'
  return <form className="sim-card grid gap-2" onSubmit={parse}>
    <label className={label}>
      Grammar sample
      <select className={field} value={sample} onChange={loadSample}>
        <option value="">Custom grammar</option>
        {grammarSamples.map((item, index) => <option key={item.title} value={index}>{item.title}</option>)}
      </select>
    </label>
    <label className={label}>
      Grammar
      <textarea className={`${field} min-h-20 resize-y`} rows={3} value={grammar} required maxLength={12000}
        spellCheck={false} onChange={event => { setGrammar(event.target.value); setSample(''); clearResult() }} />
    </label>
    <label className={label}>
      Test Input
      <input className={field} value={input} maxLength={4096} spellCheck={false}
        onChange={event => { setInput(event.target.value); setSample(''); clearResult() }} />
    </label>
    <button className="justify-self-start !border-emerald-400/60 !bg-emerald-500/[.15] font-semibold !text-emerald-800 dark:!text-emerald-200"
      type="submit" disabled={busy || !grammar.trim()}>{busy ? 'Parsing…' : 'Parse Grammar & Input'}</button>
    {error && <div role="alert" className="rounded border border-rose-400/40 bg-rose-50 dark:bg-rose-950/30 p-2 text-xs text-rose-900 dark:text-rose-200">
      REJECTED ✗ — {error}
    </div>}
  </form>
}

function GrammarVerdict({ lab }) {
  const tone = lab.accepted ? 'border-emerald-400/[.45] bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-200'
    : 'border-amber-400/[.45] bg-amber-50 dark:bg-amber-950/40 text-amber-900 dark:text-amber-200'
  return <div role="status" className={`rounded-lg border px-3 py-2 text-xs ${tone}`}>
    <strong>{lab.accepted ? 'ACCEPTED ✓' : 'REJECTED ✗'}</strong> — {lab.status_message}
    {!!lab.conflicts.length && <ul className="mt-2 space-y-1 font-mono [overflow-wrap:anywhere]">
      {lab.conflicts.map(({ row, column, alternatives }) => <li key={JSON.stringify([row, column])}>
        [{row}, {column}]: {alternatives.join(' / ')}
      </li>)}
    </ul>}
  </div>
}

export default function ParsingLabView({ lab: editorLab, section, mode, onModeChange, statements, sourceCode, selection, onStatementChange }) {
  const isLR = mode === 'lr1'
  const [sourceMode, setSourceMode] = useState('editor')
  const [customResult, setCustomResult] = useState(null)
  const [step, setStep] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const isGrammar = section === 'cfg'
  const playback = section === 'predictive' || section === 'parse-tree'
  const custom = isGrammar || sourceMode === 'custom'
  const lab = custom ? (customResult?.mode === mode ? customResult.lab : null) : editorLab
  const source = custom ? undefined : sourceCode
  const activeSelection = custom ? undefined : selection
  const parseIdentity = custom ? lab : lab?.id
  const [previous, setPrevious] = useState({ parseIdentity, source, activeSelection, mode })
  if (previous.parseIdentity !== parseIdentity || previous.source !== source || previous.activeSelection !== activeSelection || previous.mode !== mode) {
    setPrevious({ parseIdentity, source, activeSelection, mode })
    setStep(0)
    setPlaying(false)
  }
  const rows = isLR ? lab?.lr1_trace : lab?.ll1_trace
  const last = Math.max(0, (rows?.length ?? 0) - 1)
  const current = Math.min(step, last)
  const tokens = lab?.tokens
  const start = lab?.start
  const replayed = useMemo(() => rows?.length ? replay(rows, current, isLR, tokens, start) : null, [rows, current, isLR, tokens, start])
  const row = replayed && traceSnapshot(rows[current], replayed.stack, tokens, isLR)
  const lookup = row ? activeLookup(row, lab, isLR) : {}
  const rules = (isLR ? lab?.lr1_grammar : lab?.grammar) ?? []
  const activeRule = row?.rule_used ?? (row?.action === 'Expand' ? row.detail
    : row?.action === 'Reduce' ? row.detail.slice(row.detail.indexOf(' · ') + 3) : null)

  useEffect(() => {
    if (!playback || !playing || step >= last) return
    const timer = setTimeout(() => {
      setStep(step + 1)
      if (step + 1 === last) setPlaying(false)
    }, 720 / speed)
    return () => clearTimeout(timer)
  }, [playback, playing, step, last, speed])

  function updateCustomResult(result) {
    setCustomResult(result ? { mode, lab: result } : null)
    if (result) setSourceMode('custom')
  }

  function goTo(next) {
    setPlaying(false)
    setStep(next)
  }

  return <section className="parsing-lab">
    <header className="sim-header">
      <div className="sim-heading">
        <h2>{isLR ? 'LR(1) Bottom-Up Parser' : 'LL(1) Top-Down Parser'}</h2>
        {!custom && lab && <select className="sim-expression sim-statement-select" aria-label="Source statement"
          title={lab.source} value={lab.id} onChange={event => onStatementChange(event.target.value)}>
          {statements.map(item => <option key={item.id} value={item.id}>
            Line {item.line}: {item.source}
          </option>)}
        </select>}
      </div>
      <div className="sim-switch" role="group" aria-label="Parser mode">
        <button type="button" aria-pressed={!isLR} onClick={() => onModeChange('ll1')}>LL(1)</button>
        <button type="button" aria-pressed={isLR} onClick={() => onModeChange('lr1')}>LR(1)</button>
      </div>
      {!isGrammar && <div className="sim-switch" role="group" aria-label="Grammar source">
        <button type="button" aria-pressed={!custom} onClick={() => setSourceMode('editor')}>Editor Code</button>
        <button type="button" aria-pressed={custom} onClick={() => setSourceMode('custom')}>Custom CFG &amp; Samples</button>
      </div>}
      {playback && row && <div className="sim-toolbar parsing-controls" role="group" aria-label="Simulator controls">
        <div className="sim-playback">
          <button type="button" disabled={step === 0} onClick={() => goTo(step - 1)}>◀ Prev</button>
          <button type="button" disabled={step >= last} onClick={() => goTo(step + 1)}>Step ▶</button>
          <button type="button" aria-pressed={playing} disabled={step >= last} onClick={() => setPlaying(!playing)}>
            {playing ? 'Pause' : '▶ Play'}
          </button>
          <button type="button" onClick={() => goTo(0)}>Reset</button>
          <select className="sim-expression sim-speed" aria-label="Playback speed" value={speed} onChange={event => setSpeed(Number(event.target.value))}>
            <option value={0.5}>0.5x</option><option value={1}>1x</option><option value={2}>2x</option>
          </select>
          <span className="parsing-progress" aria-live={playing ? 'off' : 'polite'}>Step {current + 1} / {last + 1}</span>
        </div>
      </div>}
    </header>
    {!isGrammar && !lab && <p role="status" className="sim-notice">
      {custom ? 'Parse a grammar in CFG Explorer to use it in this view.'
        : !sourceCode?.trim() || statements?.length === 0
        ? 'No Expression to Parse — Enter code in the Source Editor'
        : 'Waiting for compiler analysis.'}
    </p>}
    <div className="sim-content">
      <div hidden={!isGrammar}><CustomGrammarForm isLR={isLR} onResult={updateCustomResult} /></div>
      {isGrammar && lab && <GrammarVerdict lab={lab} />}
      {isGrammar && <section className="sim-card grid gap-1" aria-label="Active CFG Rules">
        <h3>Active CFG Rules</h3>
        {rules.length ? <Grammar rules={rules} numbered={isLR} activeRule={activeRule} />
          : <p>Parse the grammar to see its active productions.</p>}
        {!!lab?.transformed_nonterminals?.length && <details className="sim-lookup">
          <summary>Original CFG before left recursion elimination</summary>
          <Grammar rules={lab.original_grammar} />
        </details>}
      </section>}
      {lab && section === 'sets' && <section className="parsing-card">
        <h4>FIRST &amp; FOLLOW</h4>
        <Matrix title="FIRST / FOLLOW" rowLabel="Nonterminal" columns={['FIRST', 'FOLLOW']}
          rows={firstFollowRows(lab, isLR)} active={lookup.predictive && { row: lookup.predictive.row }} />
      </section>}
      {lab && section === 'table' && <ParsingTables lab={lab} isLR={isLR} lookup={lookup} />}
      {playback && lab && !row && <p role="status">No parser trace is available for this grammar and input.</p>}
      {row && section === 'predictive' && <>
        <Simulator key={lab.id} lab={lab} row={row} replayed={replayed} previousAction={rows[current - 1]?.action}
          isLR={isLR} playing={playing} />
        <LiveLookup lab={lab} lookup={lookup} row={row} initiallyOpen={custom} />
        <details className="sim-card sim-history">
          <summary>Full Trace</summary>
          <Trace key={lab.id} rows={rows} isLR={isLR} step={current} tokens={lab.tokens} />
        </details>
      </>}
      {row && section === 'parse-tree' && <ParseTree roots={replayed.roots}
        activeId={(row.action === 'Match' ? replayed.stack.at(-1)?.id : replayed.activeId) ?? replayed.roots[0]?.id}
        step={current} isLR={isLR} terminals={lab.terminals} />}
    </div>
  </section>
}
