import { ArrowRight, Network, Quote, RefreshCw } from 'lucide-react'
import { Brand } from './Brand'
import { ROUTES } from './routes'
import './landing.css'

const FEATURES = [
  {
    icon: RefreshCw,
    title: 'Agentic research that explores and refines questions',
    text: 'Agents search, synthesize and critique, then go back for more when the evidence falls short.',
  },
  {
    icon: Network,
    title: 'Structured research maps with expandable branches',
    text: 'Findings are organized as a tree. Pick any branch and take it deeper.',
  },
  {
    icon: Quote,
    title: 'Evidence-backed findings with traceable citations',
    text: 'Open a finding to see the sources and passages behind it.',
  },
]

export function LandingPage() {
  return (
    <div className="lp">
      <header className="lp-header">
        <div className="lp-wrap lp-header-row">
          <Brand />
          <nav className="lp-nav" aria-label="Main">
            <a className="lp-link" href="#features">
              Features
            </a>
          </nav>
          <div className="lp-auth">
            <a className="lp-link" href={ROUTES.signIn}>
              Sign in
            </a>
            <a className="btn btn-primary lp-btn-sm" href={ROUTES.signUp}>
              Get started
            </a>
          </div>
        </div>
      </header>

      <main className="lp-main">
        <section className="lp-hero lp-wrap" aria-labelledby="lp-title">
          <p className="lp-eyebrow">AI research assistant for deeper questions</p>
          <h1 id="lp-title" className="lp-title">
            Research that <em>grows with your questions.</em>
          </h1>
          <p className="lp-lead">
            Explore complex topics, synthesize evidence, and build structured research maps with
            findings you can trace back to their sources.
          </p>
          <div className="lp-actions">
            <a className="btn btn-primary lp-btn" href={ROUTES.app}>
              Try Arbor
              <ArrowRight size={16} aria-hidden />
            </a>
            <a className="btn btn-secondary lp-btn" href="#features">
              Explore features
            </a>
          </div>
          <p className="lp-note">Start with one question. Follow the branches that matter.</p>
        </section>

        <section id="features" className="lp-features lp-wrap" aria-labelledby="lp-features-title">
          <h2 id="lp-features-title" className="sr-only">
            Features
          </h2>
          <ul>
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <li key={title}>
                <Icon size={20} strokeWidth={1.75} aria-hidden />
                <h3>{title}</h3>
                <p>{text}</p>
              </li>
            ))}
          </ul>
        </section>
      </main>

      <footer className="lp-footer">
        <div className="lp-wrap">© 2026 Arbor. All rights reserved.</div>
      </footer>
    </div>
  )
}
