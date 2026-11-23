import { forwardRef } from 'react'
import { BookOpen, X } from 'lucide-react'

const syntax = [
  ['Variables', 'x = 10\nlet name = "app"'],
  ['Arithmetic & comparisons', 'sum = x + 2\ndifference = x - 2\nproduct = x * 2\nquotient = x / 2\nprint(x == 10); print(x != 0)\nprint(x < 20); print(x > 0)\nprint(x <= 10); print(x >= 1)'],
  ['Conditionals', 'if (x > 0) {\n    print(x)\n} else {\n    print(0)\n}'],
  ['Loops', 'while (x > 0) {\n    x = x - 1\n}'],
  ['Comments', '// A line comment\n# Another line comment'],
  ['Output', 'print(x)'],
]

const rules = [
  ['SEC001', 'Hardcoded Secrets', 'Flags secret values embedded in assignments. The Auto-Fixer replaces the literal with an environment lookup such as env("API_KEY").', 'error'],
  ['ERR001', 'Uninitialized Variables', 'Flags a variable read before assignment. The Auto-Fixer inserts a default assignment such as x = 0 before the statement that reads it.', 'error'],
  ['ERR002', 'Division by Zero', 'Flags a divisor that resolves to zero. The Auto-Fixer replaces the divisor with 1 and adds a comment to mark the change.', 'error'],
  ['WARN001', 'Dead Code Elimination', 'Flags an if branch whose condition is known to be false. The Auto-Fixer removes the branch and retains the else body when present.', 'warning'],
  ['SYN001', 'Syntax Recovery', 'Flags lexer or parser errors. The Auto-Fixer attempts local edits, such as closing a missing parenthesis or brace, and checks that the result parses.', 'error'],
]

const GrammarModal = forwardRef(function GrammarModal(_, ref) {
  return <dialog ref={ref} className="grammar-dialog" aria-labelledby="grammar-title"
    onKeyDown={event => event.stopPropagation()}>
    <header className="panel-heading">
      <h2 id="grammar-title"><BookOpen size={18} aria-hidden="true" />Grammar &amp; Rules</h2>
      <form method="dialog">
        <button className="button home-button" aria-label="Close Grammar & Rules" type="submit" autoFocus>
          <X size={18} aria-hidden="true" />
        </button>
      </form>
    </header>
    <div className="grammar-columns">
      <section aria-labelledby="grammar-syntax">
        <h3 id="grammar-syntax"><code>.af</code> Language Syntax Reference</h3>
        {syntax.map(([title, example]) => <article className="grammar-card" key={title}>
          <h4>{title}</h4>
          <pre><code>{example}</code></pre>
        </article>)}
      </section>
      <section aria-labelledby="grammar-rules">
        <h3 id="grammar-rules">Static Analysis &amp; Auto-Fix Rules</h3>
        {rules.map(([code, title, description, severity]) => <article className="grammar-card" key={code}>
          <h4><span className={`badge ${severity}`}>{code}</span> {title}</h4>
          <p>{description}</p>
        </article>)}
      </section>
    </div>
  </dialog>
})

export default GrammarModal
