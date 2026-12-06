import { History, LogOut } from "lucide-react";
import { PilotLogo } from "./PilotLogo";

type HeaderProps = {
  username?: string | null;
  onOpenHistory?: () => void;
  onSignOut?: () => void;
};

export function Header({ username, onOpenHistory, onSignOut }: HeaderProps) {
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
      <div className="header-actions">
        {onOpenHistory && (
          <button type="button" className="header-btn" onClick={onOpenHistory}>
            <History size={15} aria-hidden="true" /> History
          </button>
        )}
        {username ? (
          <span className="user-pill">
            <span className="user-pill__avatar" aria-hidden="true">{username.slice(0, 1).toUpperCase()}</span>
            <span className="user-pill__name">{username}</span>
            {onSignOut && (
              <button type="button" className="user-pill__out" onClick={onSignOut} aria-label="Sign out" title="Sign out">
                <LogOut size={14} />
              </button>
            )}
          </span>
        ) : (
          <span className="header-status"><i aria-hidden="true" /> Pilot is online</span>
        )}
      </div>
    </header>
  );
}
