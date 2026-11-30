import { useEffect, useMemo, useRef, useState } from 'react'
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, useUpdateNodeInternals } from '@xyflow/react'
import dagre from 'dagre'
import { GitFork, Maximize, Play, Square } from 'lucide-react'
import '../index.css'

const width = 164
const height = 68
const buildInterval = 420

function AstNode({ id, data }) {
  const vertical = data.direction === 'TB'
  const updateInternals = useUpdateNodeInternals()
  useEffect(() => { updateInternals(id) }, [data.direction, id, updateInternals])

  return <div className="ast-node-shell">
    <Handle type="target" position={vertical ? Position.Top : Position.Left} isConnectable={false} />
    <div className={`ast-node-enter${data.buildMode ? ` ast-node-step${data.buildComplete ? ' ast-node-settled' : ''}` : ''}`}
      key={data.entrance} style={{ animationDelay: `${data.buildMode ? 0 : data.level * 60}ms` }}>
      <div className={`ast-card ${data.severity?.toLowerCase() ?? 'valid'}${data.building ? ' ast-card-building' : ''}`} title={data.label}>
        <strong>{data.type}</strong><code>{data.label}</code><span>Line {data.line}</span>
      </div>
    </div>
    <Handle type="source" position={vertical ? Position.Bottom : Position.Right} isConnectable={false} />
  </div>
}

const nodeTypes = { ast: AstNode }
const minimapColors = { ERROR: '#EF4444', WARNING: '#F59E0B' }
const modes = [['graph', 'Visual Graph'], ['text', 'Text Tree'], ['split', 'Split View']]

function TreeRow({ item }) {
  return <>
    <span className={`tree-type ${item.type}`}>{item.type}</span>
    <span className="tree-line">(line {item.line})</span>
    <span className="tree-value">{item.label}</span>
    {item.severity && <span className={`badge ${item.severity.toLowerCase()}`}>{item.severity}</span>}
  </>
}

function TreeBranch({ item, depth, selectLine }) {
  if (!item.children.length) {
    return <button type="button" className="tree-row tree-leaf" onClick={() => selectLine(item.line)}><TreeRow item={item} /></button>
  }
  const children = item.children.map(child => <TreeBranch key={child.id} item={child} depth={depth + 1} selectLine={selectLine} />)
  return <details open={depth < 2}>
    <summary className="tree-row"><TreeRow item={item} /></summary>
    <div className="tree-children">{item.type === 'Program'
      ? <details open><summary className="tree-row tree-field">statements:</summary><div className="tree-children">{children}</div></details>
      : children}</div>
  </details>
}

function layout(tree, direction) {
  const graph = new dagre.graphlib.Graph()
  graph.setGraph({ rankdir: direction, nodesep: 22, ranksep: 68, marginx: 16, marginy: 16 })
  graph.setDefaultEdgeLabel(() => ({}))
  const nodes = [], edges = []
  const parents = new Map()
  const items = new Map()
  function visit(item, level, parent) {
    items.set(item.id, item)
    graph.setNode(item.id, { width, height })
    nodes.push({ id: item.id, type: 'ast', data: { ...item, direction, level }, width, height })
    if (parent) {
      parents.set(item.id, parent)
      graph.setEdge(parent, item.id)
      edges.push({ id: `${parent}-${item.id}`, source: parent, target: item.id, type: 'default', animated: true })
    }
    for (const child of item.children) visit(child, level + 1, item.id)
  }
  if (tree) visit(tree, 0, null)
  dagre.layout(graph)
  for (const node of nodes) {
    const point = graph.node(node.id)
    node.position = { x: point.x - width / 2, y: point.y - height / 2 }
  }
  return { nodes, edges, parents, items }
}

function connectedEdges(graph, id) {
  const connected = new Set()
  for (let child = id, parent = graph.parents.get(child); parent; child = parent, parent = graph.parents.get(child)) {
    connected.add(`${parent}-${child}`)
  }
  const descendants = [graph.items.get(id)].filter(Boolean)
  while (descendants.length) {
    const item = descendants.pop()
    for (const child of item.children) {
      connected.add(`${item.id}-${child.id}`)
      descendants.push(child)
    }
  }
  return connected
}

function reducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export default function AstGraphCanvas({ tree, selectLine, highlightLine, theme }) {
  const [direction, setDirection] = useState('LR')
  const [mode, setMode] = useState('graph')
  const [entrance, setEntrance] = useState(0)
  const [build, setBuild] = useState(null)
  const [hovered, setHovered] = useState(null)
  const [selected, setSelected] = useState(null)
  const [dragPositions, setDragPositions] = useState(null)
  const flow = useRef(null)
  const graph = useMemo(() => layout(tree, direction), [tree, direction])
  const showGraph = mode !== 'text'
  const showText = mode !== 'graph'
  const activeBuild = build?.tree === tree ? build : null
  const building = Boolean(activeBuild?.running)
  const total = graph.nodes.length
  const step = building ? activeBuild.step : total
  const active = building ? graph.nodes[step - 1] : null
  const highlighted = useMemo(() => connectedEdges(graph, hovered ?? selected), [graph, hovered, selected])
  // Layout visits nodes in DFS preorder. Edges follow the same order, minus the root.
  const nodes = useMemo(() => graph.nodes.slice(0, step).map(node => ({
    ...node,
    ...(dragPositions?.graph === graph ? dragPositions.positions.get(node.id) : undefined),
    data: { ...node.data, entrance, building: node.id === active?.id,
      buildMode: Boolean(activeBuild), buildComplete: Boolean(activeBuild) && !building },
  })), [graph, step, dragPositions, entrance, active, activeBuild, building])
  const edges = useMemo(() => graph.edges.slice(0, Math.max(0, step - 1)).map(edge => {
    const highlightedEdge = highlighted.has(edge.id)
    const className = [building && 'ast-edge-enter', highlightedEdge && 'ast-edge-highlighted'].filter(Boolean).join(' ')
    return { ...edge, className, zIndex: highlightedEdge ? 1 : 0 }
  }), [graph, highlighted, step, building])

  function fitView() {
    flow.current?.fitView({ padding: .18, maxZoom: 1, duration: reducedMotion() ? 0 : 500 })
  }

  useEffect(() => {
    if (!showGraph || !total) return
    const frame = requestAnimationFrame(() => {
      if (!active) {
        fitView()
        return
      }
      const parent = graph.parents.get(active.id)
      const focus = parent ? [{ id: parent }, { id: active.id }] : [{ id: active.id }]
      flow.current?.fitView({ nodes: focus, padding: .22, maxZoom: 1, duration: reducedMotion() ? 0 : 300 })
    })
    return () => cancelAnimationFrame(frame)
  }, [active, graph, mode, showGraph, total])

  useEffect(() => {
    setEntrance(value => value + 1)
    setBuild(null)
    setHovered(null)
    setSelected(null)
  }, [tree, showGraph])

  useEffect(() => {
    if (!building || !showGraph) return
    const timer = setTimeout(() => {
      setBuild(previous => previous === activeBuild
        ? { ...previous, step: Math.min(step + 1, total), running: step < total }
        : previous)
    }, buildInterval)
    return () => clearTimeout(timer)
  }, [activeBuild, building, showGraph, step, total])

  function animate() {
    if (!total) return
    if (building) {
      setBuild({ tree, step: total, running: false })
      return
    }
    setHovered(null)
    setSelected(null)
    highlightLine(null)
    setEntrance(value => value + 1)
    setBuild({ tree, step: 1, running: true })
  }

  function moveNodes(changes) {
    const movement = changes.filter(change => change.type === 'position' && change.position)
    if (!movement.length) return
    setDragPositions(previous => {
      const positions = new Map(previous?.graph === graph ? previous.positions : undefined)
      for (const { id, position } of movement) positions.set(id, { position })
      return { graph, positions }
    })
  }

  return <section className="panel stage-panel" aria-label="Parser AST">
    <header className="panel-heading"><h2><GitFork size={16} />Parser AST</h2></header>
    <div className="ast-toolbar">
      <div className="segmented ast-modes" role="group" aria-label="AST view mode">
        {modes.map(([value, label]) => <button key={value} aria-pressed={value === mode} onClick={() => setMode(value)}>{label}</button>)}
      </div>
      {showGraph && <div className="graph-actions"><div className="segmented" role="group" aria-label="AST layout">
        {['TB', 'LR'].map(value => <button key={value} aria-pressed={value === direction} onClick={() => setDirection(value)}>{value}</button>)}
      </div><button className="button small" onClick={animate} disabled={!tree}>
        {building ? <><Square size={13} />Stop Build</> : <><Play size={13} />Animate Build</>}
      </button>
        {active && <span className="badge repaired ast-build-progress" role="status">
          Step {step} / {total}: {active.data.type} (Line {active.data.line})
        </span>}
        <button className="button small" onClick={fitView} disabled={!tree}><Maximize size={13} />Fit View</button>
      </div>}
    </div>
    {tree ? <div className={`ast-views ${mode}`}>
      {showGraph && <div className="graph-area"><ReactFlow
      colorMode={theme} nodes={nodes} edges={edges} onNodesChange={moveNodes}
      nodeTypes={nodeTypes} onInit={instance => { flow.current = instance }}
      onNodeMouseEnter={(_, item) => { setHovered(item.id); highlightLine(item.data.line) }}
      onNodeMouseLeave={() => { setHovered(null); highlightLine(selected ? graph.items.get(selected)?.line : null) }}
      onNodeClick={(_, item) => { setSelected(item.id); selectLine(item.data.line) }}
      onPaneClick={() => { setSelected(null); highlightLine(null) }}
      nodesConnectable={false} elementsSelectable={false}
      minZoom={.08} maxZoom={2} fitView fitViewOptions={{ padding: .18, maxZoom: 1 }}>
      <Background gap={20} size={1} color="var(--graph-grid)" bgColor="var(--graph-canvas)" />
      <MiniMap pannable zoomable bgColor="var(--graph-canvas)" maskColor="var(--graph-mask)" nodeColor={item => minimapColors[item.data.severity] ?? 'var(--emerald)'} />
      <Controls showInteractive={false} />
      </ReactFlow></div>}
      {showText && <div className="ast-text-tree" aria-label="Collapsible AST"><TreeBranch key={tree.id} item={tree} depth={0} selectLine={selectLine} /></div>}
    </div> : <div className="empty-state">The AST will appear once the source parses.</div>}
  </section>
}
