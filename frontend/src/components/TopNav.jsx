import { useRef } from 'react'
import { BookOpen, Github, House, Moon, Sun, Terminal } from 'lucide-react'
import GrammarModal from './GrammarModal.jsx'

export default function TopNav({ home, theme, toggleTheme }) {
  const grammar = useRef(null)
  return <header className="studio-nav flex h-14 shrink-0 items-center justify-between gap-3 px-5">
    <div className="brand">
      <span className="brand-icon bg-gradient-to-r from-emerald-500 to-teal-500 text-slate-950"><Terminal size={20} /></span>
      <h1>AutoFix <span>Compiler</span></h1>
      <button className="button home-button" aria-label="Home" title="Home" onClick={home}><House size={15} /></button>
    </div>
    <div className="studio-nav-actions flex shrink-0 items-center gap-3">
      <a className="button home-button" href="https://github.com/Amara570/AutoFix-Compiler" target="_blank"
        rel="noopener noreferrer" aria-label="GitHub Repository" title="GitHub Repository"><Github size={17} /></a>
      <button className="button home-button grammar-trigger" type="button" aria-haspopup="dialog"
        aria-label="Grammar & Rules" title="Grammar & Rules" onClick={() => grammar.current.showModal()}>
        <BookOpen size={16} aria-hidden="true" /><span>Grammar &amp; Rules</span>
      </button>
      <button className="button theme-toggle" type="button" aria-label="Dark theme"
        aria-pressed={theme === 'dark'} onClick={toggleTheme}>
        {theme === 'light' ? <><Sun size={15} aria-hidden="true" />Light</> : <><Moon size={15} aria-hidden="true" />Dark</>}
      </button>
      <span className="language-chip engine-badge">AI-Assisted Compiler Engine</span>
    </div>
    <GrammarModal ref={grammar} />
  </header>
}
