import { useState } from 'react'
import { CircleAlert, CircleCheck, Layers, Search } from 'lucide-react'

const columns = ['Name', 'Kind', 'Type', 'Scope', 'Init', 'Refs', 'Declared At']

export default function SemanticPanel({ symbols, selectLine, highlightLine }) {
  const [search, setSearch] = useState('')
  const [kind, setKind] = useState('')
  const query = search.trim().toLowerCase()
  const filteredSymbols = symbols.filter(symbol =>
    (!kind || (kind === 'uninitialized' ? !symbol.initialized : symbol.kind === kind))
    && [symbol.name, symbol.kind, symbol.type, symbol.scope, symbol.declared_at].some(value => value.toLowerCase().includes(query)))

  return <section className="panel stage-panel" aria-label="Semantic analysis" onMouseLeave={() => highlightLine(null)}>
    <header className="token-filters flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 px-5 py-3.5">
      <h2 className="mono flex items-center gap-2 text-xs font-semibold tracking-wider text-slate-300">
        <Layers size={16} className="text-emerald-300" aria-hidden="true" />SYMBOL TABLE ({filteredSymbols.length})
      </h2>
      <div className="nav-actions">
        <label className="token-search">
          <Search size={14} aria-hidden="true" />
          <input className="rounded-lg border border-slate-800 bg-[#070E12] py-1.5 pl-8 pr-3 text-xs text-slate-200 focus:border-emerald-500/60"
            type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search symbol..." aria-label="Search symbol" />
        </label>
        <select aria-label="Symbol kind" value={kind} onChange={event => setKind(event.target.value)}>
          <option value="">All Kinds</option>
          {['variable', 'secret', 'builtin', 'function', 'parameter', 'class', 'import', 'exception', 'uninitialized'].map(item => <option key={item}>{item}</option>)}
        </select>
      </div>
    </header>
    <div className="stage-body">
      <div className="table-wrap overflow-x-auto"><table className="symbol-table mono">
        <thead className="text-slate-400"><tr>{columns.map(title => <th className="whitespace-nowrap px-3.5 py-3" key={title} scope="col">{title}</th>)}</tr></thead>
        <tbody>{filteredSymbols.map(item => {
          const line = Number(item.declared_at.match(/^L(\d+):/)?.[1])
          return <tr key={`${item.scope}:${item.name}`}>
            <td className="whitespace-nowrap px-3.5 py-3 font-bold text-white">{item.name}</td>
            <td className="whitespace-nowrap px-3.5 py-3"><span className="inline-flex rounded-full border border-emerald-500/40 bg-emerald-500/[.15] px-2 py-0.5 text-emerald-300">{item.kind}</span></td>
            <td className="whitespace-nowrap px-3.5 py-3 font-medium text-amber-400">{item.type}</td>
            <td className="whitespace-nowrap px-3.5 py-3 text-slate-400">{item.scope}</td>
            <td className="whitespace-nowrap px-3.5 py-3">{item.initialized
              ? <span className="inline-flex items-center gap-1 whitespace-nowrap text-emerald-300"><CircleCheck size={13} aria-hidden="true" />Yes</span>
              : <span className="inline-flex items-center gap-1 whitespace-nowrap text-red-400"><CircleAlert size={13} aria-hidden="true" />No</span>}</td>
            <td className={`whitespace-nowrap px-3.5 py-3 ${item.refs ? '' : 'text-amber-300/80'}`}>{item.refs}</td>
            <td className="whitespace-nowrap px-3.5 py-3">{line ? <button type="button" className="line-link text-left" onClick={() => selectLine(line)}
              onMouseEnter={() => highlightLine(line)} onMouseLeave={() => highlightLine(null)}
              onFocus={() => highlightLine(line)} onBlur={() => highlightLine(null)}>{item.declared_at}</button> : item.declared_at}</td>
          </tr>
        })}
        {!filteredSymbols.length && <tr><td colSpan={7} className="muted whitespace-nowrap px-3.5 py-3">{symbols.length ? 'No symbols match your filters.' : 'No symbols available.'}</td></tr>}
        </tbody>
      </table></div>
    </div>
  </section>
}
