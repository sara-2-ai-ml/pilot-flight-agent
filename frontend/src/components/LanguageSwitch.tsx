import { Globe } from "lucide-react";
import { useI18n, type Lang } from "../i18n";

const OPTIONS: { lang: Lang; label: string; name: string }[] = [
  { lang: "sq", label: "SQ", name: "Shqip" },
  { lang: "en", label: "EN", name: "English" },
];

/** SQ | EN — switches the whole website; remembered for the next visit. */
export function LanguageSwitch({ compact = false }: { compact?: boolean }) {
  const { lang, setLang, tr } = useI18n();
  return (
    <div
      className={`lang-switch ${compact ? "lang-switch--compact" : ""}`}
      role="radiogroup"
      aria-label={tr("Language", "Gjuha")}
    >
      {!compact && <Globe size={14} aria-hidden="true" className="lang-switch__icon" />}
      {OPTIONS.map((option) => (
        <button
          key={option.lang}
          type="button"
          role="radio"
          aria-checked={lang === option.lang}
          lang={option.lang}
          title={option.name}
          className={`lang-switch__option ${lang === option.lang ? "is-active" : ""}`}
          onClick={() => setLang(option.lang)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
