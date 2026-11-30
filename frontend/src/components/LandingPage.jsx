import { useEffect, useState } from 'react'
import { ArrowRight, Braces, Check, Code2, Github, GitFork, ListChecks, ListTree, Pause, Play, ScanLine, ShieldCheck, Sparkles, Table2, Terminal } from 'lucide-react'
import '../index.css'

const stages = [
  { id: 'lexer', title: 'Tokens', badge: 'Lexical', icon: ScanLine, detail: 'Tokenizes source with exact line, column, and character span positions.' },
  { id: 'parser', title: 'Parser', badge: 'AST', icon: GitFork, detail: 'Builds an interactive tree of statements and expressions.' },
  { id: 'semantic', title: 'Semantic', badge: 'Symbols', icon: ListChecks, detail: 'Finds unsafe divisors, hardcoded secrets, and undeclared variables.' },
  { id: 'tac', title: 'Optimizer', badge: 'TAC IR', icon: ListTree, detail: 'Lowers the syntax tree into three-address code.' },
  { id: 'fix', title: 'AI Auto-Fixer', badge: 'Repairs', icon: Sparkles, detail: 'Repairs flagged lines and verifies the revised program.' },
  { id: 'codegen', title: 'Codegen & VM', badge: 'Python', icon: Braces, detail: 'Emits and runs Python from the verified syntax tree.' },
]

const capabilities = [
  { id: 'lexer', title: 'Dual-Mode Python & .af Support', icon: Code2, detail: 'Paste standard Python code or .af scripts with automatic syntax detection and live Monaco diagnostics.' },
  { id: 'parser', title: 'Interactive AST Graph (TB & LR)', icon: GitFork, detail: 'Explore hierarchical syntax trees with smooth orientation morphing, step-by-step build animation, and text tree sync.' },
  { id: 'semantic', title: 'Searchable Token & Symbol Tables', icon: Table2, detail: 'Inspect lexical spans, variable types, scope levels (Lvl 0 / Lvl 1), initialization status, and reference counts.' },
  { id: 'tac', title: 'Three-Address Code (TAC IR)', icon: ListTree, detail: 'Lower high-level statements, loops, and branches into numbered intermediate instructions with temporaries and labels.' },
  { id: 'fix', title: 'Multi-Pass AI Auto-Fixer', icon: Sparkles, detail: 'Automatically repair missing colons, unclosed brackets, variable typos, division by zero, and dead branches with side-by-side diffs.' },
  { id: 'codegen', title: 'Security & Runtime Sandbox', icon: ShieldCheck, detail: 'Flag hardcoded credentials (SEC001), inspect static rules in the Grammar Guide, and execute verified code in a live terminal.' },
]

const phases = [
  { title: 'Detect', status: 'Scanning for issues' },
  { title: 'Repair', status: 'AI repair pass' },
  { title: 'Execute', status: 'Verified & executed' },
]

const demoLines = [
  { buggy: 'api_key = "sk-live-992"', fixed: 'api_key = env("API_KEY")', rule: 'SEC001' },
  { buggy: 'ratio = 100 / 0', fixed: 'ratio = 100 / 1', rule: 'ERR002' },
  { buggy: 'total = price + tax', fixed: 'tax = 0', rule: 'ERR001' },
]
const repository = 'https://github.com/Amara570/AutoFix-Compiler'
const inspectCard = 'landing-inspect-card group relative h-full w-full cursor-pointer overflow-hidden text-left transition-all duration-300 hover:-translate-y-1.5 hover:border-emerald-400/60 hover:shadow-[0_12px_35px_rgba(16,185,129,0.18)] motion-reduce:transform-none motion-reduce:transition-none'
const inspectIcon = 'transition-all duration-300 group-hover:scale-110 group-hover:bg-emerald-500/20 group-hover:text-emerald-800 dark:group-hover:text-emerald-300 motion-reduce:transform-none motion-reduce:transition-none'

function SectionIntro({ id, eyebrow, title, subtitle, tone }) {
  return <header className="mx-auto mb-10 max-w-2xl text-center">
    <span className={`inline-flex rounded-full border px-3 py-1 text-[10px] font-semibold tracking-[.16em] ${tone}`}>
      {eyebrow}
    </span>
    <h2 id={id} className="mt-3 text-3xl font-extrabold tracking-tight text-slate-900 dark:text-white sm:text-4xl">{title}</h2>
    <p className="mt-2 text-sm text-slate-600 dark:text-slate-400 sm:text-base">{subtitle}</p>
  </header>
}

function DemoCode({ text }) {
  const parts = text.split(/("[^"]*"|\b\d+\b|\benv\b|[=+/])/g)
  return <code>{parts.map((part, index) => index % 2
    ? <span className={part.startsWith('"') ? 'demo-string' : /^\d/.test(part) ? 'demo-number' : 'demo-operator'} key={index}>{part}</span>
    : part)}</code>
}

function RepairDemo() {
  const [step, setStep] = useState(0)
  const [playing, setPlaying] = useState(() => !window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  useEffect(() => {
    if (!playing) return
    const timer = window.setTimeout(() => setStep((step + 1) % phases.length), 4500)
    return () => window.clearTimeout(timer)
  }, [playing, step])

  return <div className="landing-demo-enter mx-auto w-full max-w-lg lg:col-span-6">
    <section className="landing-demo p-4" data-phase={step} aria-labelledby="landing-demo-title">
      <header className="landing-demo-header">
        <span className="landing-demo-icon"><Terminal size={16} aria-hidden="true" /></span>
        <div><h2 id="landing-demo-title">Self-Healing Code</h2><span>Interactive Auto-Fix Demo</span></div>
        <button type="button" className="landing-demo-play" onClick={() => setPlaying(!playing)}
          aria-label={playing ? 'Pause demo' : 'Play demo'} title={playing ? 'Pause demo' : 'Play demo'}>
          {playing ? <Pause size={15} aria-hidden="true" /> : <Play size={15} aria-hidden="true" />}
        </button>
      </header>
      <div className="landing-demo-meta">
        <span>example.af</span><span className="landing-demo-mode"><i aria-hidden="true" />{phases[step].status}</span>
      </div>
      <div className="landing-demo-screen" key={step}>
        <ol>
          {demoLines.map(({ buggy, fixed, rule }, index) => <li key={rule} className="py-1.5" style={{ '--line-delay': `${index * 110}ms` }}>
            <span className="demo-line-number" aria-hidden="true">0{index + 1}</span>
            <span className="demo-line-code">
              {step === 1 ? <><span className="demo-code-before" aria-hidden="true"><DemoCode text={buggy} /></span>
                <span className="demo-code-after"><DemoCode text={fixed} /></span></> :
                <DemoCode text={step === 0 ? buggy : fixed} />}
            </span>
            {step === 0 && <span className={`demo-rule ${rule === 'SEC001' ? 'demo-rule-security' : ''}`}>{rule}</span>}
            {step === 2 && <Check className="demo-line-check" size={13} aria-hidden="true" />}
          </li>)}
        </ol>
        {step !== 2 && <span className="demo-beam" aria-hidden="true" />}
      </div>
      <div className="landing-demo-status">
        {step === 2 ? <span className="demo-verified">✓ 3 Issues Auto-Fixed • Exit 0</span> :
          <span>{step === 0 ? '3 issues flagged' : 'Applying verified replacements'}</span>}
      </div>
      <div className="landing-demo-steps" role="group" aria-label="Demo step">
        {phases.map(({ title }, index) => <button key={title} type="button" aria-pressed={step === index}
          onClick={() => { setStep(index); setPlaying(false) }}>{index + 1}. {title}</button>)}
      </div>
    </section>
  </div>
}

function moveSpotlight(event) {
  if (event.pointerType === 'touch') return
  const surface = event.currentTarget
  const bounds = surface.getBoundingClientRect()
  surface.style.setProperty('--spotlight-x', `${event.clientX - bounds.left}px`)
  surface.style.setProperty('--spotlight-y', `${event.clientY - bounds.top}px`)
}

export default function LandingPage({ open }) {
  return <main className="landing">
    <header className="landing-nav mx-auto flex h-[72px] w-full max-w-7xl shrink-0 items-center justify-between gap-3 px-6 lg:px-10">
      <div className="brand"><span className="brand-icon" aria-hidden="true"><Terminal size={19} /></span><strong>AutoFix <span>Compiler</span></strong></div>
      <a className="landing-github" href={repository} target="_blank" rel="noopener noreferrer" aria-label="GitHub" title="GitHub">
        <Github size={20} aria-hidden="true" />
      </a>
    </header>

    <section className="landing-hero mx-auto flex w-full max-w-7xl items-center px-6 pt-6 pb-8 lg:min-h-[calc(100vh-72px)] lg:px-10"
      aria-labelledby="hero-title" onPointerMove={moveSpotlight}>
      <div className="landing-grid" aria-hidden="true" />
      <div className="landing-aurora" aria-hidden="true" />
      <div className="grid w-full grid-cols-1 items-center gap-8 lg:grid-cols-12 lg:gap-10">
        <div className="hero-copy space-y-4 lg:col-span-6">
          <span className="hero-badge"><Sparkles size={13} aria-hidden="true" />AI-Assisted Compiler Engine</span>
          <h1 id="hero-title" className="text-4xl font-extrabold leading-[1.12] tracking-tight sm:text-5xl sm:leading-[1.12] xl:text-[3.25rem]">
            Visualize, Analyze{' '}<br className="hidden lg:block" />
            &amp; <span>Auto-Heal Code</span>{' '}<br className="hidden lg:block" />at Compile Time
          </h1>
          <p className="max-w-xl text-sm leading-relaxed text-slate-600 dark:text-slate-400 sm:text-base sm:leading-relaxed">
            Follow your source through six compiler stages, from tokens and syntax trees to AI-assisted repairs and runnable Python.
          </p>
          <div className="landing-hero-actions">
            <button type="button" className="hero-launch" onClick={() => open()}>
              <Terminal size={17} aria-hidden="true" />Launch Compiler Studio<ArrowRight size={16} aria-hidden="true" />
            </button>
            <button type="button" className="hero-sample" onClick={() => open('fix', 'python_buggy')}>Try Python sample</button>
          </div>
        </div>
        <RepairDemo />
      </div>
    </section>

    <section className="hero-showcase" aria-labelledby="pipeline-title">
      <SectionIntro id="pipeline-title" eyebrow="ARCHITECTURE" title="Compiler Pipeline"
        subtitle="Six deterministic and AI-assisted stages from raw source to verified execution."
        tone="border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-300" />
      <div className="relative grid auto-rows-fr grid-cols-1 gap-4 pt-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 xl:pt-[26px]">
        <div className="pipeline-track hidden xl:block" aria-hidden="true" />
        {stages.map(({ id, title, badge, icon: Icon, detail }, index) => <div className="pipeline-stage" key={id}
          style={{ '--stage-delay': `${300 + index * 65}ms` }}>
          <button type="button" onClick={() => open(id)} onPointerMove={moveSpotlight}
            className={`${inspectCard} showcase-card flex flex-col justify-between gap-2 rounded-lg border border-emerald-200 dark:border-[#25413b] bg-slate-100 dark:bg-[#081014] p-3`}>
            <span className="showcase-stage-meta">
              <span className={`showcase-icon ${inspectIcon}`}><Icon size={16} aria-hidden="true" /></span>
              <span className="showcase-stage-badge">{badge}</span>
            </span>
            <strong>{title}</strong>
            <span className="text-xs leading-snug text-slate-600 dark:text-slate-400">{detail}</span>
            <span aria-hidden="true" className="open-stage mt-1 text-[11px] font-semibold text-emerald-800 dark:text-emerald-300 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
              Open Stage →
            </span>
          </button>
        </div>)}
      </div>
    </section>
    <section className="hero-showcase" aria-labelledby="capabilities-title">
      <SectionIntro id="capabilities-title" eyebrow="STUDIO FEATURES" title="Engine Capabilities"
        subtitle="Built for deep compiler inspection, static security analysis, and automated repair."
        tone="border-teal-500/30 bg-teal-500/10 text-teal-800 dark:text-teal-300" />
      <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
        {capabilities.map(({ id, title, icon: Icon, detail }) => <button key={id} type="button"
          onClick={() => open(id)} onPointerMove={moveSpotlight}
          className={`${inspectCard} flex flex-col items-start rounded-xl border border-slate-200 dark:border-slate-800/80 bg-white dark:bg-[#081014]/90 p-5`}>
          <span className={`mb-3 inline-flex rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2 text-emerald-800 dark:text-emerald-300 ${inspectIcon}`}>
            <Icon size={18} aria-hidden="true" />
          </span>
          <strong className="text-sm font-bold text-slate-900 dark:text-slate-100">{title}</strong>
          <span className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-400">{detail}</span>
        </button>)}
      </div>
    </section>
    <footer className="landing-footer border-t border-slate-200 dark:border-slate-800/80 bg-slate-100 dark:bg-slate-950/60 px-6 py-6 backdrop-blur-md">
      <div className="landing-footer-content flex flex-wrap items-center justify-between gap-x-6 gap-y-4">
        <div><strong>AutoFix Compiler</strong><p>Static Analysis &amp; AI-Assisted Code Repair Engine</p></div>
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
