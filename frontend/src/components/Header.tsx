import { History, LogIn, LogOut } from "lucide-react";
import { useI18n } from "../i18n";
import { LanguageSwitch } from "./LanguageSwitch";
import { PilotLogo } from "./PilotLogo";

type HeaderProps = {
  username?: string | null;
  onOpenHistory?: () => void;
  onSignOut?: () => void;
  /** Present while signed out: opens the sign-in card. */
  onSignIn?: () => void;
};

export function Header({ username, onOpenHistory, onSignOut, onSignIn }: HeaderProps) {
  const { tr } = useI18n();
  return (
    <header className="site-header">
      <a className="brand-lockup" href="/" aria-label={tr("Pilot — home", "Pilot — kreu")}>
        <span className="brand-mark" aria-hidden="true">
          <PilotLogo />
        </span>
        <span className="brand-text">
          <span className="brand-name">Pilot</span>
          <span className="brand-tag">{tr("AI travel companion", "Udhëtime me AI")}</span>
        </span>
      </a>
      <nav className="site-nav" aria-label={tr("Main", "Kryesore")}>
        <a href="#how-it-works">{tr("How it works", "Si funksionon")}</a>
        <a href="#search">{tr("Search", "Kërko")}</a>
        <a href="https://github.com/sara-2-ai-ml/pilot-flight-agent" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
      </nav>
      <div className="header-actions">
        <LanguageSwitch />
        {onOpenHistory && (
          <button type="button" className="header-btn" onClick={onOpenHistory}>
            <History size={15} aria-hidden="true" /> {tr("History", "Historiku")}
          </button>
        )}
        {username ? (
          <span className="user-pill">
            <span className="user-pill__avatar" aria-hidden="true">{username.slice(0, 1).toUpperCase()}</span>
            <span className="user-pill__name">{username}</span>
            {onSignOut && (
              <button type="button" className="user-pill__out" onClick={onSignOut} aria-label={tr("Sign out", "Dil")} title={tr("Sign out", "Dil")}>
                <LogOut size={14} />
              </button>
            )}
          </span>
        ) : onSignIn ? (
          <button type="button" className="header-btn header-btn--signin" onClick={onSignIn}>
            <LogIn size={15} aria-hidden="true" /> {tr("Sign in", "Hyr")}
          </button>
        ) : (
          <span className="header-status"><i aria-hidden="true" /> {tr("Pilot is online", "Pilot është online")}</span>
        )}
      </div>
    </header>
  );
}
