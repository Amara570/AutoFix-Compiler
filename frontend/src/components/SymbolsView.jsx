import { useState } from 'react'
import { Layers, Search } from 'lucide-react'

const columns = ['Name', 'Type', 'Scope', 'Value', 'Size']

export default function SymbolsView({ symbols, selectLine, highlightLine }) {
  const [search, setSearch] = useState('')
  const [kind, setKind] = useState('')
  const query = search.trim().toLowerCase()
  const filteredSymbols = symbols.filter(symbol =>
    (!kind || (kind === 'uninitialized' ? !symbol.initialized : symbol.kind === kind))
    && [symbol.name, symbol.kind, symbol.type, symbol.scope, symbol.value, symbol.size, symbol.declared_at]
      .some(value => value?.toLowerCase().includes(query)))

  return <section className="panel stage-panel" aria-label="Symbol Table" onMouseLeave={() => highlightLine(null)}>
    <header className="token-filters flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800/80 px-5 py-3.5">
      <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-slate-100">
        <Layers size={16} className="text-emerald-800 dark:text-emerald-300" aria-hidden="true" />Symbol Table:
      </h2>
      <div className="nav-actions">
        <label className="token-search">
          <Search size={14} aria-hidden="true" />
          <input className="rounded-lg border border-slate-300 dark:border-slate-800 bg-white dark:bg-[#081014] py-1.5 pl-8 pr-3 text-xs text-slate-700 dark:text-slate-200 focus:border-emerald-500/60"
            type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search symbol..." aria-label="Search symbol" />
        </label>
        <select aria-label="Symbol kind" value={kind} onChange={event => setKind(event.target.value)}>
          <option value="">All Kinds</option>
          {['variable', 'secret', 'builtin', 'function', 'parameter', 'class', 'import', 'exception', 'uninitialized'].map(item => <option key={item}>{item}</option>)}
        </select>
      </div>
    </header>
    <div className="stage-body">
      <div className="table-wrap bg-white dark:bg-[#050B0E]"><table className="symbol-table w-full table-fixed font-mono text-sm">
        <colgroup>
          <col className="w-[18%]" /><col className="w-[14%]" /><col className="w-[21%]" />
          <col className="w-[31%]" /><col className="w-[16%]" />
        </colgroup>
        <thead className="bg-slate-100 dark:bg-[#081014] text-teal-800 dark:text-teal-300"><tr>{columns.map(title => <th key={title} scope="col">{title}</th>)}</tr></thead>
        <tbody>{filteredSymbols.map(item => {
          const line = Number(item.declared_at?.match(/^L(\d+):/)?.[1])
          const uninitialized = item.value === 'Uninitialized'
          return <tr key={`${item.scope}:${item.name}:${item.declared_at}`}
            className={`border-b border-slate-200 dark:border-slate-800/80 transition-colors hover:bg-emerald-500/5 ${line ? 'cursor-pointer' : ''}`}
            onClick={line ? () => selectLine(line) : undefined}
            onMouseEnter={line ? () => highlightLine(line) : undefined}
            onMouseLeave={line ? () => highlightLine(null) : undefined}>
            <td className="font-medium text-slate-900 dark:text-slate-100">{line ? <button type="button" className="text-left hover:underline"
              onFocus={() => highlightLine(line)} onBlur={() => highlightLine(null)}
              aria-label={`Go to ${item.name} on line ${line}`}>{item.name}</button> : item.name}</td>
            <td className="text-teal-800 dark:text-teal-300">{item.type}</td>
            <td className="text-slate-700 dark:text-slate-300">{item.scope}</td>
            <td className={uninitialized ? 'text-amber-800 dark:text-amber-400' : 'text-emerald-800 dark:text-emerald-200'}>{item.value}</td>
            <td className="text-slate-600 dark:text-slate-400">{item.size}</td>
          </tr>
        })}
        {!filteredSymbols.length && <tr><td colSpan={5} className="muted">{symbols.length ? 'No symbols match your filters.' : 'No symbols available.'}</td></tr>}
        </tbody>
      </table></div>
    </div>
  </section>
}
