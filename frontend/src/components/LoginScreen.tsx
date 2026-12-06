import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Eye, EyeOff, Lock, User } from "lucide-react";
import { login, type Me } from "../api/client";
import { PilotLogo } from "./PilotLogo";

type LoginScreenProps = {
  onSignedIn: (me: Me) => void;
};

export function LoginScreen({ onSignedIn }: LoginScreenProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const usernameRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    usernameRef.current?.focus();
  }, []);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password) {
      setError("Enter your username and password.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      onSignedIn(await login(username.trim(), password));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed. Please try again.");
      setPassword("");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="login-screen">
      <div className="login-card" role="main">
        <div className="login-card__top">
          <span className="login-card__logo"><PilotLogo size={46} idSuffix="login" /></span>
          <span className="login-card__label">Pilot · Boarding</span>
        </div>

        <h1 className="login-card__title">
          Welcome <em>aboard.</em>
        </h1>
        <p className="login-card__lead">Sign in to plan trips with Pilot and pick up where you left off.</p>

        <form className="login-form" onSubmit={handleSubmit} noValidate>
          <label className="login-field">
            <span><User size={13} aria-hidden="true" /> Username</span>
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
            <span><Lock size={13} aria-hidden="true" /> Password</span>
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
                aria-label={showPassword ? "Hide password" : "Show password"}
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
            {submitting ? "Checking in…" : "Sign in"}
            {!submitting && <ArrowRight size={17} aria-hidden="true" />}
          </button>
        </form>

        <div className="login-card__perforation" aria-hidden="true" />
        <p className="login-card__note">Private demo — ask Sara for access.</p>
      </div>
    </div>
  );
}
