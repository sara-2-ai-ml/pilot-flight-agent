import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Eye, EyeOff, Lock, User, X } from "lucide-react";
import { login, type Me } from "../api/client";
import { PilotLogo } from "./PilotLogo";
import { useI18n } from "../i18n";

type LoginScreenProps = {
  onSignedIn: (me: Me) => void;
  /** Shown over the landing page: the visitor can close it and keep looking around. */
  onClose?: () => void;
  /** Why sign-in is needed right now (e.g. "Sign in to search flights."). */
  lead?: string;
};

export function LoginScreen({ onSignedIn, onClose, lead }: LoginScreenProps) {
  const { tr } = useI18n();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const usernameRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    usernameRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!onClose) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password) {
      setError(tr("Enter your username and password.", "Shkruaj emrin e përdoruesit dhe fjalëkalimin."));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      onSignedIn(await login(username.trim(), password));
    } catch (err) {
      setError(err instanceof Error ? err.message : tr("Sign-in failed. Please try again.", "Hyrja dështoi. Provo sërish."));
      setPassword("");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className={`login-screen ${onClose ? "login-screen--modal" : ""}`}
      onMouseDown={(event) => {
        if (onClose && event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="login-card"
        role={onClose ? "dialog" : "main"}
        aria-modal={onClose ? true : undefined}
        aria-labelledby="login-title"
      >
        {onClose && (
          <button type="button" className="login-card__close" onClick={onClose} aria-label={tr("Close sign-in", "Mbyll hyrjen")}>
            <X size={16} />
          </button>
        )}
        <div className="login-card__top">
          <span className="login-card__logo"><PilotLogo size={46} idSuffix="login" /></span>
          <span className="login-card__label">{tr("Pilot · Boarding", "Pilot · Imbarkim")}</span>
        </div>

        <h1 className="login-card__title" id="login-title">
          {tr("Welcome", "Mirë se")} <em>{tr("aboard.", "erdhe në bord.")}</em>
        </h1>
        <p className="login-card__lead">{lead ?? tr("Sign in to plan trips with Pilot and pick up where you left off.", "Hyr për të planifikuar udhëtime me Pilot dhe vazhdo aty ku e le.")}</p>

        <form className="login-form" onSubmit={handleSubmit} noValidate>
          <label className="login-field">
            <span><User size={13} aria-hidden="true" /> {tr("Username", "Përdoruesi")}</span>
            <input
              ref={usernameRef}
              name="username"
              autoComplete="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              disabled={submitting}
            />
          </label>

          <label className="login-field">
            <span><Lock size={13} aria-hidden="true" /> {tr("Password", "Fjalëkalimi")}</span>
            <span className="login-field__password">
              <input
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                disabled={submitting}
              />
              <button
                type="button"
                className="login-field__toggle"
                onClick={() => setShowPassword((value) => !value)}
                aria-label={showPassword ? tr("Hide password", "Fshih fjalëkalimin") : tr("Show password", "Shfaq fjalëkalimin")}
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </span>
          </label>

          {error && (
            <p className="login-error" role="alert">
              {error}
            </p>
          )}

          <button type="submit" className="login-submit" disabled={submitting}>
            {submitting ? tr("Checking in…", "Po kontrolloj…") : tr("Sign in", "Hyr")}
            {!submitting && <ArrowRight size={17} aria-hidden="true" />}
          </button>
        </form>

        <div className="login-card__perforation" aria-hidden="true" />
        <p className="login-card__note">{tr("Private demo — ask Sara for access.", "Demo private — kërko qasje te Sara.")}</p>
      </div>
    </div>
  );
}
