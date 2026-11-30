import { useState } from 'react'
import { Search } from 'lucide-react'

const colors = {
  Keyword: 'text-emerald-800 dark:text-emerald-300',
  Identifier: 'text-slate-900 dark:text-slate-100',
  Operator: 'text-cyan-800 dark:text-cyan-300',
  Constant: 'text-amber-800 dark:text-amber-300',
  Separator: 'text-slate-600 dark:text-slate-400',
  'Invalid Token': 'text-rose-800 dark:text-rose-300',
}

const separators = new Set([
  'DELIMITER', 'PUNCTUATION', 'SEPARATOR', '(', ')', '{', '}', '[', ']', ';', ':', ',', '.',
  'LPAREN', 'RPAREN', 'LBRACE', 'RBRACE', 'LBRACKET', 'RBRACKET', 'COMMA', 'SEMICOLON', 'COLON', 'DOT',
  'NEWLINE', 'NL', 'INDENT', 'DEDENT', 'COMMENT', 'EOF', 'ENDMARKER',
])
const constants = new Set([
  'NUMBER', 'STRING', 'LITERAL', 'CONSTANT', 'INT_LITERAL', 'FLOAT_LITERAL',
  'true', 'false', 'True', 'False', 'None', '...',
])
const readableMarkers = { NEWLINE: '↵', NL: '↵', INDENT: '↦', DEDENT: '↤', EOF: 'EOF', ENDMARKER: 'EOF' }
const teachingKeywords = new Set(['int', 'let', 'if', 'else', 'while', 'def', 'return', 'print'])

function tokenType({ type, lexeme }) {
  if (type === 'ERRORTOKEN') return 'Invalid Token'
  if (constants.has(type) || /^(?:F|T)STRING_/.test(type)) return 'Constant'
  if (separators.has(type)) return 'Separator'
  if (type === 'KEYWORD' || teachingKeywords.has(lexeme) || /^[a-z]+$/.test(type)) return 'Keyword'
  if (type === 'IDENTIFIER' || type === 'NAME') return 'Identifier'
  return 'Operator'
}

export default function TokensView({ tokens, highlightToken, selectToken }) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const query = search.trim().toLowerCase()
  const rows = tokens.map(token => ({
    token,
    label: tokenType(token),
    lexeme: readableMarkers[token.type] ?? token.lexeme ?? String(token.value ?? ''),
  }))
  const filteredTokens = rows.filter(({ label, lexeme, token }) => (!category || label === category)
    && [label, lexeme, token.lexeme, token.type].some(value => value?.toLowerCase().includes(query)))
  const categories = Object.keys(colors).filter(label => label !== 'Invalid Token'
    || category === label || rows.some(row => row.label === label))

  return <section className="panel stage-panel" aria-label="Lexer tokens" onMouseLeave={() => highlightToken(null)}>
    <header className="token-filters flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800/80 px-5 py-3.5">
      <h2 className="font-mono text-xs font-semibold text-teal-800 dark:text-teal-300">Tokens ({filteredTokens.length})</h2>
      <div className="nav-actions">
        <label className="token-search tokens-lexeme-search">
          <Search size={14} aria-hidden="true" />
          <input className="w-48 rounded-lg border border-slate-300 dark:border-slate-800 bg-white dark:bg-[#081014] py-1.5 pl-8 pr-3 text-xs text-slate-700 dark:text-slate-200 focus:border-emerald-500/60 sm:w-56"
            type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search lexeme..." aria-label="Search lexeme or token type" />
        </label>
        <select aria-label="Token type" value={category} onChange={event => setCategory(event.target.value)}>
          <option value="">All Types</option>
          {categories.map(label => <option key={label}>{label}</option>)}
        </select>
      </div>
    </header>
    <div className="token-table-scroll bg-white dark:bg-[#050B0E]">
      <table className="token-table w-full font-mono text-sm">
        <colgroup><col /><col className="token-type-column" /></colgroup>
        <thead className="sticky top-0 border-b border-slate-200 dark:border-slate-800/80 text-teal-800 dark:text-teal-300">
          <tr><th scope="col">Lexeme</th><th scope="col">Token Type</th></tr>
        </thead><tbody>
        {filteredTokens.map(({ token, label, lexeme }) => <tr key={token.index}
          className="cursor-pointer border-b border-slate-200 dark:border-slate-800/80 transition-colors hover:bg-emerald-500/5"
          onClick={() => selectToken(token)}
          onMouseEnter={() => highlightToken(token)} onMouseLeave={() => highlightToken(null)}>
          <td className="font-medium text-slate-900 dark:text-slate-100">
            <button type="button" className="token-lexeme text-left hover:underline"
              onFocus={() => highlightToken(token)} onBlur={() => highlightToken(null)}
              aria-label={`Go to ${lexeme} on line ${token.line}, column ${token.column}`}>{lexeme}</button>
          </td>
          <td className={colors[label]}>{label}</td>
        </tr>)}
        {!filteredTokens.length && <tr><td colSpan={2} className="muted">{tokens.length ? 'No tokens match your filters.' : 'No tokens available.'}</td></tr>}
      </tbody></table>
    </div>
  </section>
}
