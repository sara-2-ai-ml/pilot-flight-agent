import { PilotLogo } from "./PilotLogo";

export function Header() {
  return (
    <header className="site-header">
      <a className="brand-lockup" href="/" aria-label="Pilot — home">
        <span className="brand-mark" aria-hidden="true">
          <PilotLogo />
        </span>
        <span className="brand-text">
          <span className="brand-name">Pilot</span>
          <span className="brand-tag">AI travel companion</span>
        </span>
      </a>
      <nav className="site-nav" aria-label="Main">
        <a href="#how-it-works">How it works</a>
        <a href="#search">Search</a>
        <a href="https://github.com/sara-2-ai-ml/pilot-flight-agent" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
      </nav>
      <span className="header-status"><i aria-hidden="true" /> Pilot is online</span>
    </header>
  );
}
