import { useState } from 'react'
import { Search } from 'lucide-react'

const categories = [
  ['', 'All Categories'], ['keyword', 'Keywords'], ['identifier', 'Identifiers'],
  ['literal', 'Literals'], ['operator', 'Operators'], ['delimiter', 'Delimiters'],
]

const operators = {
  '=': 'ASSIGN', '+': 'PLUS', '-': 'MINUS', '*': 'MUL', '/': 'DIV',
  '//': 'FLOOR_DIV', '%': 'MOD', '**': 'POW',
  '+=': 'ADD_ASSIGN', '-=': 'SUB_ASSIGN', '*=': 'MUL_ASSIGN', '/=': 'DIV_ASSIGN',
  '==': 'EQ', '!=': 'NE', '<': 'LT', '>': 'GT', '<=': 'LE', '>=': 'GE',
}
const delimiters = {
  '(': 'LPAREN', ')': 'RPAREN', '{': 'LBRACE', '}': 'RBRACE', '[': 'LBRACKET', ']': 'RBRACKET',
  ';': 'SEMICOLON', ':': 'COLON', ',': 'COMMA', '.': 'DOT',
  LBRACKET: 'LBRACKET', RBRACKET: 'RBRACKET', COMMA: 'COMMA',
  INDENT: 'INDENT', DEDENT: 'DEDENT', NEWLINE: 'NEWLINE', NL: 'NL', COMMENT: 'COMMENT', EOF: 'EOF',
}
const badgeColor = {
  identifier: 'bg-indigo-500/[.15] border-indigo-500/40 text-indigo-300',
  operator: 'bg-teal-500/[.15] border-teal-500/40 text-teal-300',
  number: 'bg-amber-500/[.15] border-amber-500/40 text-amber-300',
  string: 'bg-emerald-500/[.15] border-emerald-500/40 text-emerald-300',
  keyword: 'bg-purple-500/[.15] border-purple-500/40 text-purple-300',
  delimiter: 'bg-slate-800/80 border-slate-700 text-slate-300',
}

function describe(type) {
  if (type === 'IDENTIFIER') return { name: type, category: 'identifier', color: 'identifier' }
  if (type === 'STRING' || type.startsWith('FSTRING_')) return { name: type, category: 'literal', color: 'string' }
  if (['NUMBER', 'INT_LITERAL', 'FLOAT_LITERAL', 'true', 'false', 'True', 'False', 'None'].includes(type)) {
    return { name: type.toUpperCase(), category: 'literal', color: 'number' }
  }
  if (Object.hasOwn(delimiters, type)) return { name: delimiters[type], category: 'delimiter', color: 'delimiter' }
  if (/^[a-z]+$/.test(type)) return { name: type.toUpperCase(), category: 'keyword', color: 'keyword' }
  return { name: operators[type] ?? type, category: 'operator', color: 'operator' }
}

export default function TokenVisualizer({ tokens, highlightLine, selectLine }) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const query = search.trim().toLowerCase()
  const filteredTokens = tokens.map((token, index) => ({
    ...token, index, ...describe(token.type),
    display: token.value === null ? '—' : JSON.stringify(token.value),
  })).filter(token => (!category || token.category === category)
    && (token.type + ' ' + token.name + ' ' + token.display).toLowerCase().includes(query))

  return <section className="panel stage-panel" aria-label="Lexer tokens" onMouseLeave={() => highlightLine(null)}>
    <header className="token-filters flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 px-5 py-3.5">
      <h2 className="mono text-xs font-semibold tracking-wider text-slate-300"># TOKENS ({filteredTokens.length})</h2>
      <div className="nav-actions">
        <label className="token-search">
          <Search size={14} aria-hidden="true" />
          <input className="rounded-lg border border-slate-800 bg-[#070E12] py-1.5 pl-8 pr-3 text-xs text-slate-200 focus:border-emerald-500/60"
            type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search token or value" aria-label="Search token or value" />
        </label>
        <select aria-label="Token category" value={category} onChange={event => setCategory(event.target.value)}>
          {categories.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
        </select>
      </div>
    </header>
    <div className="token-table-scroll">
      <table className="token-table mono"><colgroup>
        <col className="token-index" /><col className="token-type-column" /><col />
        <col className="token-position" /><col className="token-span" />
      </colgroup><thead className="sticky top-0 border-b border-slate-800/80 text-xs text-slate-400"><tr>
        {['#', 'Type', 'Value', 'Line:Col', 'Span'].map(title => <th key={title} scope="col">{title}</th>)}
      </tr></thead><tbody>
        {filteredTokens.map(token => <tr key={token.index} onMouseEnter={() => highlightLine(token.line)} onMouseLeave={() => highlightLine(null)}>
          <td>{token.index}</td><td><span className={`token-type inline-flex rounded-full border px-2 py-0.5 ${badgeColor[token.color]}`}>{token.name}</span></td>
          <td>{token.display}</td><td><button className="line-link" onClick={() => selectLine(token.line)}
            onFocus={() => highlightLine(token.line)} onBlur={() => highlightLine(null)}>{token.line}:{token.column}</button></td>
          <td>{token.span ?? (token.start != null && token.end != null ? `[${token.start}..${token.end}]` : '—')}</td>
        </tr>)}
        {!filteredTokens.length && <tr><td colSpan={5} className="muted">{tokens.length ? 'No tokens match your filters.' : 'No tokens available.'}</td></tr>}
      </tbody></table>
    </div>
  </section>
}
