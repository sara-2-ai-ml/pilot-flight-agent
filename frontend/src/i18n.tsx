/**
 * Two languages, one switch: English and Albanian (Shqip).
 *
 * Strings live next to the code that shows them: `tr("Search flights", "Kërko fluturime")`.
 * The choice is remembered in localStorage; the first visit follows the browser
 * (Albanian browsers start in Albanian).
 *
 * Pilot's own chat replies follow the language each message is written in. Messages the
 * website writes itself (search form, quick replies) are sent with `reply_language`, so
 * the answer comes back in the language the visitor picked.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Lang = "en" | "sq";

const STORAGE_KEY = "pilot_lang";

function initialLang(): Lang {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "en" || saved === "sq") return saved;
  } catch {
    // storage blocked (private mode): fall back to the browser language
  }
  const browser = typeof navigator !== "undefined" ? navigator.language.toLowerCase() : "en";
  return browser.startsWith("sq") ? "sq" : "en";
}

// Read by plain helpers (date and number formatting) that aren't React components.
let currentLang: Lang = typeof window !== "undefined" ? initialLang() : "en";

export function getLang(): Lang {
  return currentLang;
}

/** Locale for dates and numbers. */
export function locale(): string {
  return currentLang === "sq" ? "sq-AL" : "en-GB";
}

/** Pick the string for the current language (for helpers outside components). */
export function tr(en: string, sq: string): string {
  return currentLang === "sq" ? sq : en;
}

type LanguageContextValue = {
  lang: Lang;
  setLang: (lang: Lang) => void;
  tr: (en: string, sq: string) => string;
};

const LanguageContext = createContext<LanguageContextValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(currentLang);

  const setLang = useCallback((next: Lang) => {
    currentLang = next;
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // not fatal: the choice just won't survive a reload
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const value = useMemo<LanguageContextValue>(
    () => ({ lang, setLang, tr: (en: string, sq: string) => (lang === "sq" ? sq : en) }),
    [lang, setLang],
  );
  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}

export function useI18n(): LanguageContextValue {
  const value = useContext(LanguageContext);
  if (!value) throw new Error("useI18n must be used inside <LanguageProvider>");
  return value;
}
