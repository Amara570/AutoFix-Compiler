import { useState } from 'react'
import { ArrowRight, Braces, Github, GitFork, ListChecks, ScanLine, Sparkles, Terminal } from 'lucide-react'

const stages = [
  { id: 'lexer', title: 'Lexer', icon: ScanLine, detail: 'Tokenizes source with exact line and column positions.', focus: 0 },
  { id: 'parser', title: 'Parser AST', icon: GitFork, detail: 'Builds an interactive tree of statements and expressions.', focus: 2 },
  { id: 'semantic', title: 'Semantic Analyzer', icon: ListChecks, detail: 'Finds unsafe divisors, hardcoded secrets, and undeclared variables.', focus: 1 },
  { id: 'fix', title: 'AI Auto-Fixer', icon: Sparkles, detail: 'Repairs flagged lines and verifies the revised program.', focus: 1 },
  { id: 'codegen', title: 'Python Codegen', icon: Braces, detail: 'Emits executable Python from the verified AST.', focus: 2 },
]
const original = ['password = "demo-secret"', 'average = 40 / 0', 'print(average)']
const repaired = ['password = env("PASSWORD")', 'average = 40 / 1', 'print(average)']
const repository = 'https://github.com/Amara570/AutoFix-Compiler'

function CodePreview({ title, source, focus, variant }) {
  return <div className={`hero-code ${variant}`}>
    <h3><span />{title}</h3>
    <ol>{source.map((line, index) => <li key={line} className={index === focus ? 'preview-focus' : ''}>
      <span aria-hidden="true">{index + 1}</span><code>{line}</code>
    </li>)}</ol>
  </div>
}

export default function LandingHero({ open }) {
  const [active, setActive] = useState(3)
  return <main className="landing">
    <div className="landing-ambient" aria-hidden="true" />
    <div className="landing-grid" aria-hidden="true" />
    <header className="landing-nav">
      <div className="brand"><span className="brand-icon" aria-hidden="true"><Terminal size={19} /></span><strong>AutoFix <span>Compiler</span></strong></div>
      <a className="landing-github" href={repository} target="_blank" rel="noopener noreferrer" aria-label="GitHub" title="GitHub">
        <Github size={20} aria-hidden="true" />
      </a>
    </header>

    <section className="hero-content" aria-labelledby="hero-title">
      <h1 id="hero-title">Visualize, Analyze &amp;<br /><span className="bg-gradient-to-r from-emerald-300 via-teal-300 to-cyan-300">Auto-Heal Code</span> at Compile Time</h1>
      <p>Follow your source through five compiler stages, from tokens and syntax trees to AI-assisted repairs and runnable Python.</p>
      <button className="hero-launch bg-gradient-to-r from-emerald-500 to-teal-500 font-semibold text-slate-950 shadow-[0_0_28px_rgba(16,185,129,0.4)] hover:-translate-y-1 hover:from-emerald-400 hover:to-teal-400" onClick={() => open()}>
        <Terminal size={17} />Launch Compiler Studio<ArrowRight size={17} />
      </button>
    </section>

    <section className="hero-showcase" aria-label="Compiler pipeline showcase">
      <div className="hero-preview border-slate-800 bg-slate-900/75">
        <header><span className="preview-window" aria-hidden="true"><i /><i /><i /></span><h2>Repair Preview</h2><span className="preview-file">example.af</span></header>
        <div className="preview-grid">
          <CodePreview title="Original" source={original} focus={stages[active].focus} variant="before" />
          <CodePreview title="Auto-fixed" source={repaired} focus={stages[active].focus} variant="after" />
        </div>
      </div>
      <div className="landing-pipeline">
        {stages.map(({ id, title, icon: Icon, detail }, index) => <button key={id} onMouseEnter={() => setActive(index)}
          onFocus={() => setActive(index)} onClick={() => open(id)} className="showcase-card border-slate-800 bg-slate-900/75 hover:-translate-y-2 hover:border-emerald-500/50">
          <span className="showcase-icon"><Icon size={18} /></span><strong>{title}</strong><span>{detail}</span>
        </button>)}
      </div>
    </section>
    <footer className="landing-footer border-t border-slate-800/80 bg-slate-950/60 px-6 py-6 backdrop-blur-md">
      <div className="landing-footer-content flex flex-wrap items-center justify-between gap-x-6 gap-y-4">
        <div>
          <strong>AutoFix Compiler</strong>
          <p>Static Analysis &amp; AI-Assisted Code Repair Engine</p>
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-3">
          <a className="landing-github footer-github" href={repository} target="_blank" rel="noopener noreferrer" aria-label="GitHub Repository" title="GitHub Repository">
            <Github size={16} aria-hidden="true" />
          </a>
          <p>© 2026 AutoFix Compiler</p>
        </div>
      </div>
    </footer>
  </main>
}
